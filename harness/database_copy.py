"""Databases the project itself starts and removes: database.provider "project".

The project declares two commands. They receive a name that only this job uses and free
local ports, and leave the connection in a KEY=VALUE file. The controller never restores,
edits or removes containers of any other name.
"""
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

LOCAL = {'127.0.0.1', 'localhost', '::1'}
PORT = re.compile(r'[a-z][a-z0-9_]*')


def selected(h):
    return h.database_config()['provider'] == 'project'


def validate(h):
    db = h.database_config(); cfg = h.config()
    for name in ('start', 'stop'):
        step = db.get(name)
        h.require(isinstance(step, dict) and isinstance(step.get('command'), list) and step['command'] and
                  all(isinstance(v, str) for v in step['command']) and isinstance(step.get('env', {}), dict) and
                  all(isinstance(v, str) for v in step.get('env', {}).values()),
                  f'database.{name} necesita command como lista de argumentos y, si hace falta, env.')
        h.require('${DB_COPY}' in json.dumps(step), f'database.{name} debe usar ${{DB_COPY}}: es el nombre propio de cada trabajo.')
    ports = db.get('ports')
    h.require(isinstance(ports, list) and ports and all(isinstance(v, str) and PORT.fullmatch(v) for v in ports) and
              len(set(ports)) == len(ports), 'database.ports es una lista de nombres únicos, por ejemplo ["db"].')
    for name in ('container', 'environment'):
        h.require(isinstance(db.get(name), str) and '${DB_COPY}' in db[name], f'database.{name} debe incluir ${{DB_COPY}}.')
    h.require(db['container'].startswith('${DB_COPY}'), 'database.container debe empezar por ${DB_COPY}.')
    h.safe_path(h.ROOT, db['environment'].replace('${DB_COPY}', 'copy'))
    h.require(isinstance(db.get('testAccount'), str) and db['testAccount'], 'Indica database.testAccount: la cuenta de prueba de la copia, sin contraseña.')
    declared = [bool(cfg.get('migrate')), bool(cfg.get('migrationFiles')), bool(db.get('historySql'))]
    h.require(all(declared) or not any(declared), 'Con una copia propia, migrate, migrationFiles y database.historySql van juntos o no van.')
    h.require(not any(declared) or db['historySql'].lstrip().upper().startswith('SELECT '), 'historySql debe ser SELECT del historial de migraciones, con orden estable.')


def names(h, s):
    return {'DB_COPY': s['container'], **{'DB_PORT_' + k.upper(): str(v) for k, v in s.get('dbPorts', {}).items()}}


def fill(h, text, values):
    for key in re.findall(r'\$\{([^}]*)\}', text):
        h.require(key in values, 'Variable desconocida en database: ' + key)
    return re.sub(r'\$\{([^}]*)\}', lambda m: values[m.group(1)], text)


def command(h, s, name, log):
    step = h.database_config()[name]; values = names(h, s)
    env = h.clean_env(); env.update({k: fill(h, v, values) for k, v in step.get('env', {}).items()})
    # The copy's data is ignored by Git, so it only exists next to the controller, not in the job's worktree.
    h.run([fill(h, v, values) for v in step['command']], cwd=h.ROOT, env=env, log=h.jobdir(s['id'])/log)


def containers(h, s):
    """Containers of this copy, oldest first. The random name is what makes them ours."""
    listed = h.run(['docker', 'ps', '-a', '--no-trunc', '--format', '{{.Names}}']).splitlines()
    own = [v for v in listed if v == s['container'] or v.startswith(s['container'] + '-')]
    rows = json.loads(h.run(['docker', 'inspect', *own])) if own else []
    return sorted(rows, key=lambda v: v['Created'])


def identities(rows):
    return {v['Name'].lstrip('/'): v['Id'] for v in rows}


def isolated(h, rows):
    for row in rows:
        h.require(row.get('HostConfig', {}).get('NetworkMode') != 'host', 'La copia usa la red del equipo: debe publicar solo sus puertos.')
        for bindings in (row.get('HostConfig', {}).get('PortBindings') or {}).values():
            h.require(all(v.get('HostIp') in LOCAL for v in bindings or []), 'La copia quedó abierta a la red: publica sus puertos solo en 127.0.0.1.')


def connection(h, s):
    """Read the project's file. Every address in it has to be local."""
    path = h.safe_path(h.ROOT, fill(h, h.database_config()['environment'], names(h, s)))
    h.require(path.is_file(), 'La copia no dejó su archivo de conexión: ' + str(path.relative_to(h.ROOT)))
    values = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'): continue
        key, mark, value = line.partition('=')
        h.require(mark and re.fullmatch('[A-Z_][A-Z0-9_]*', key), 'El archivo de conexión solo admite líneas CLAVE=valor.')
        h.require(key not in h.ENV_KEYS, 'El archivo de conexión no puede cambiar ' + key)
        host = value if key.endswith('HOST') else None
        if '://' in value:
            # Only what follows the scheme matters: jdbc:postgresql:// has two.
            try: host = urlsplit('db' + value[value.index('://'):]).hostname
            except ValueError: host = ''
            host = host or ''
        if host is not None:
            h.require(host in LOCAL, key + ' no apunta a este equipo; la copia no puede usar otra base.')
        values[key] = value
    h.require(values, 'El archivo de conexión de la copia está vacío.')
    return values


def create(h, s):
    db = h.database_config(); taken = set(s.get('ports', {}).values()); s['dbPorts'] = {}
    h.require(not containers(h, s), 'Ya existe una copia con el nombre de este trabajo; no se reutiliza.')
    for name in db['ports']:
        port = h.available_port()
        while port in taken: port = h.available_port()
        taken.add(port); s['dbPorts'][name] = port
    s['database'] = db.get('name', 'postgres')
    s['databaseUser'] = db.get('user', 'postgres')
    s['databaseCopy'] = {'container': fill(h, db['container'], names(h, s)), 'containers': {}}
    h.save(s, 'database_copy_requested')
    command(h, s, 'start', 'database-start.log')
    rows = containers(h, s); known = identities(rows)
    main = s['databaseCopy']['container']
    h.require(main in known, 'La copia no creó el contenedor ' + main)
    s['databaseCopy']['containers'] = known
    s['containerId'] = known[main]
    h.save(s, 'database_copy_created')
    inspect(h, s, rows)
    h.atomic(h.jobdir(s['id'])/'secrets.json', connection(h, s))
    history = h.migration_history(s)
    (h.jobdir(s['id'])/'migrations-before.txt').write_text(history)
    s['migrationBefore'] = h.hashlib.sha256(history.encode()).hexdigest()
    h.save(s, 'database_copy_ready')


def inspect(h, s, rows=None):
    rows = containers(h, s) if rows is None else rows
    h.require(s.get('containerId') and identities(rows) == s['databaseCopy']['containers'],
              'Los contenedores de la copia no son los que creó este trabajo; hay que revalidar.')
    isolated(h, rows)
    if not all(v['State']['Running'] for v in rows):
        raise h.RuntimeStopped('La copia está detenida. verify puede volver a encenderla; no cambia sus datos.')
    return next(v for v in rows if v['Id'] == s['containerId'])


def resume(h, s):
    rows = containers(h, s)
    h.require(rows and identities(rows) == s['databaseCopy']['containers'], 'Contenedores sustituidos o ausentes; no se inician.')
    isolated(h, rows)
    # A login exits if its database is not listening yet, so they start in the order they were created.
    for _ in range(30):
        stopped = [v for v in rows if not v['State']['Running']]
        if not stopped: break
        h.run(['docker', 'start', stopped[0]['Id']]); time.sleep(2)
        rows = containers(h, s)
    inspect(h, s, rows)


def remove(h, s):
    """Safe to repeat after an interruption, also when start failed halfway."""
    if not s.get('databaseCopy'): return
    known = s['databaseCopy']['containers']
    found = identities(containers(h, s))
    h.require(not known or all(known.get(k) == v for k, v in found.items()), 'Contenedores sustituidos; no se eliminan.')
    command(h, s, 'stop', 'database-stop.log')
    left = [v['Name'].lstrip('/') for v in containers(h, s)]
    h.require(not left, 'database.stop terminó, pero dejó contenedores: ' + ', '.join(left))
    s.pop('containerId', None); s.pop('databaseCopy')
    (h.jobdir(s['id'])/'secrets.json').unlink(missing_ok=True)
    h.save(s, 'database_copy_removed')
