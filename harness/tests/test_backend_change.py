"""What a backend diff does to the API and to dangerous places, with invented shops and orders."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backend_change as backend
import lane

CONTROLLER='''package shop.orders;
import org.springframework.web.bind.annotation.GetMapping;
/** Orders of the shop. */
@RestController
@RequestMapping("/api/orders")
public class OrdersController {
    private final OrdersService service;

    @GetMapping("/{id}")
    @PreAuthorize("hasRole('SELLER')")
    @Operation(summary = "One order")
    public OrderView one(@PathVariable Long id) {
        return service.one(id);
    }

    @PostMapping
    @PreAuthorize("hasRole('SELLER')")
    @ResponseStatus(HttpStatus.CREATED)
    public OrderView create(@Valid @RequestBody NewOrder data, @RequestParam(required = false) String source) {
        return service.create(data);
    }
}
'''
DTOS='''package shop.orders.dto;
public final class OrderDtos {
    /** What the seller reads. */
    public record OrderView(Long id, @JsonProperty("title") String name, List<Item> items) { }
    public record NewOrder(@NotBlank String name, String notes) { }
    public enum Priority { LOW, HIGH }
}
'''
SERVICE='''package shop.orders;
@Service
public class OrdersService {
    private static final int SHOWN = 10;
    public OrderView one(Long id) {
        Order order = find(id);
        String label = order.name().trim();
        return new OrderView(order.id(), label, order.items());
    }
    public List<OrderView> latest(Filter filter) {
        if (filter.days() > 30) {
            throw new BadRequestException("Up to thirty days");
        }
        return search(filter).stream().limit(SHOWN).toList();
    }
    @Transactional
    public void rename(Long id, String name) {
        Order order = find(id);
        order.setName(name);
    }
    @Transactional(readOnly = true)
    public int total(Long id) {
        return find(id).items().size();
    }
}
'''
NEST='''import { Controller, Get } from '@nestjs/common';
@Controller('orders')
export class OrdersController {
  constructor(private readonly service: OrdersService) {}

  @Get(':id')
  @UseGuards(SellerGuard)
  one(@Param('id') id: string, @Query('lang') lang?: string) {
    return this.service.one(id)
  }
}
'''
EXPRESS='''const router = express.Router()
router.get('/orders/:id', seller, async (req, res) => {
  const order = await find(req.params.id)
  if (!order) return res.status(404).json({ error: 'Not found' })
  res.json({ id: order.id, name: order.name, items })
})
module.exports = router
'''
TYPES='''export interface OrderResponse {
  id: string;
  name: string;
}
export class CreateOrderDto {
  @IsString() name: string;
  @IsOptional() @IsString() notes?: string;
}
export type OrderFilter = {
  days?: number
}
'''
FASTAPI='''"""Orders of the shop."""
router = APIRouter()

class OrderIn(BaseModel):
    name: str
    notes: str | None = None

class OrderOut(BaseModel):
    id: int
    name: str

@router.get("/orders/{order_id}", response_model=OrderOut)
async def one(order_id: int, lang: str = "es"):
    """One order."""
    order = find(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Not found")
    return {"id": order.id, "name": order.name}
'''


class ChangeTests(unittest.TestCase):
    def review(self,path,before,*edits):
        after=before
        for old,new in edits:self.assertEqual(after.count(old),1,old);after=after.replace(old,new)
        return lane.compared(backend,path,before.encode(),after.encode())

    def free(self,path,before,cases):
        for name,edits in cases.items():
            with self.subTest(case=name):
                value=self.review(path,before,*(edits if isinstance(edits,list) else [edits]));self.assertEqual((value['areas'],value['contract']),([],[]))

    def breaks(self,path,before,cases):
        for name,edits in cases.items():
            with self.subTest(case=name):self.assertTrue(self.review(path,before,*(edits if isinstance(edits,list) else [edits]))['contract'])


class ContractTests(ChangeTests):
    def test_spring_endpoints(self):
        endpoint='''    @GetMapping("/latest")
    @PreAuthorize("hasRole('SELLER')")
    public List<OrderView> latest() {
        return service.latest();
    }
    @PostMapping
'''
        self.free('src/main/java/shop/OrdersController.java',CONTROLLER,{
            'comments and formatting':[('/** Orders of the shop. */','// Orders'),('one(@PathVariable Long id) {','one(\n        @PathVariable Long id\n    ) {')],
            'documentation':('@Operation(summary = "One order")','@Operation(summary = "An order, with its items", description = "x")'),
            'optional parameter':('@RequestParam(required = false) String source','@RequestParam(required = false) String source, @RequestParam(defaultValue = "es") String lang'),
            'new endpoint behind a known door':('    @PostMapping\n',endpoint),
            'inside a method':('return service.one(id);','OrderView order = service.one(id);\n        return order;')})
        self.breaks('src/main/java/shop/OrdersController.java',CONTROLLER,{
            'route':('@GetMapping("/{id}")','@GetMapping("/{id}/detail")'),'base route':('"/api/orders"','"/api/v2/orders"'),'method':('@PostMapping','@PutMapping'),
            'parameter renamed':('String source','String origin'),'parameter now required':('@RequestParam(required = false) String source','@RequestParam String source'),
            'new required parameter':('@PathVariable Long id) {','@PathVariable Long id, @RequestParam String lang) {'),'parameter removed':(', @RequestParam(required = false) String source',''),
            'parameter type':('@PathVariable Long id','@PathVariable String id'),'return type':('public OrderView one','public OrderDetail one'),
            'status':('HttpStatus.CREATED','HttpStatus.OK'),'status removed':('    @ResponseStatus(HttpStatus.CREATED)\n',''),
            'endpoint removed':(CONTROLLER[CONTROLLER.index('    @GetMapping("/{id}")'):CONTROLLER.index('    @PostMapping')],'')})

    def test_java_data_shapes(self):
        path='src/main/java/shop/orders/dto/OrderDtos.java'
        self.free(path,DTOS,{
            'added at the end of a response':('List<Item> items)','List<Item> items, BigDecimal weight)'),'added in the middle':('Long id, @JsonP','Long id, String code, @JsonP'),
            'optional in a request':('String notes)','String notes, @Size(max = 20) String color)'),'documented':('Long id, @JsonP','@Schema(description = "Internal number") Long id, @JsonP'),
            'a new type':('public enum Priority','public record Item2(@NotNull Long id) { }\n    public enum Priority')})
        self.breaks(path,DTOS,{
            'field removed':(', List<Item> items',''),'field renamed':('String notes','String remarks'),'type changed':('Long id','String id'),'json name changed':('"title"','"name"'),
            'json name dropped':('@JsonProperty("title") ',''),'validation added':('String notes)','@NotBlank String notes)'),'validation relaxed':('@NotBlank String name','String name'),
            'new required field':('String notes)','String notes, @NotNull Long shop)'),'type removed':('    public record NewOrder(@NotBlank String name, String notes) { }\n',''),
            'value added to a list of values':('LOW, HIGH','LOW, MEDIUM, HIGH'),'value removed':('LOW, HIGH','LOW')})
        bean='package shop;\n@Data\npublic class ProfileResponse {\n    private Long id;\n    private String city;\n}\n'
        self.free('src/main/java/shop/ProfileResponse.java',bean,{'field added':('    private String city;','    private String city;\n    private String country;')})
        self.breaks('src/main/java/shop/ProfileResponse.java',bean,{'hidden':('    private String city;','    @JsonIgnore\n    private String city;'),'renamed':('city','town'),'annotation':('@Data','@Data\n@JsonNaming(Snake.class)')})
        self.free('src/main/java/shop/Internal.java',bean.replace('ProfileResponse','Internal').replace('@Data\n',''),{'a class that no client sees':('city','town')})

    def test_what_a_service_accepts_and_answers(self):
        path='src/main/java/shop/OrdersService.java'
        self.free(path,SERVICE,{'another text':('"Up to thirty days"','"Choose up to thirty days"'),'another figure':('SHOWN = 10','SHOWN = 20'),'a calculation':('order.name().trim()','order.name().strip()'),
                                'a read in a transaction that only reads':('find(id).items().size()','find(id).items().size() + 1')})
        self.breaks(path,SERVICE,{'condition of a rejection':('filter.days() > 30','filter.days() > 7'),'another error':('new BadRequestException','new ConflictException'),
                                  'new rejection':('Order order = find(id);\n        String','Order order = find(id);\n        if (order.closed()) { throw new GoneException("Closed"); }\n        String'),
                                  'new validation':('return search','validateFilter(filter);\n        return search'),'collected error':('return search','errors.add("Something is wrong");\n        return search')})
        self.breaks(path,SERVICE.replace('order.name().trim()','order.code("ON_HOLD")'),{'a code that travels':('"ON_HOLD"','"PAUSED"')})
        self.assertEqual(lane.compared(backend,path,SERVICE.encode(),None)['contract'],['borra un archivo del backend'])

    def test_values_and_lists_that_decide_what_is_accepted(self):
        java='class Orders {\n  static final int DAYS = 30;\n  void a(int d) {\n    boolean late = d > 3;\n    if (late || d > DAYS) { throw new Bad("Too late"); }\n  }\n}\n'
        self.breaks('src/main/java/shop/Orders.java',java,{'constant':('DAYS = 30','DAYS = 7'),'value of the condition':('d > 3','d > 1')})
        self.breaks('src/orders.ts',"export type State = 'open' | 'closed'\nconst MAX_ITEMS = 5\n",{'one value more':("'closed'","'closed' | 'lost'"),'a limit':('= 5','= 9')})
        self.breaks('app/orders.py','class OrderSerializer(ModelSerializer):\n    class Meta:\n        fields = ["id"]\n\ndef a():\n    return OrderOut(id=1, name="x")\n',{'published fields':('["id"]','["id", "cost"]'),'argument of an answer':('id=1, ','')})

    def test_nest_and_express(self):
        self.free('src/orders.controller.ts',NEST,{'optional parameter':('lang?: string','lang?: string, @Query(\'page\') page?: string'),
                                                   'new endpoint':("  @Get(':id')","  @Get('latest')\n  @UseGuards(SellerGuard)\n  latest() { return this.service.latest() }\n\n  @Get(':id')")})
        self.breaks('src/orders.controller.ts',NEST,{'route':("@Get(':id')","@Get('one/:id')"),'method':("@Get(':id')","@Post(':id')"),'required parameter':('lang?: string','lang: string'),
                                                     'new required parameter':('lang?: string',"lang?: string, @Query('page') page: string"),'base route':("@Controller('orders')","@Controller('sales')")})
        self.free('server/orders.js',EXPRESS,{'field added':('items })','items, weight: order.weight })'),'logged':("  res.json({ id","  console.log('One order')\n  res.json({ id"),
                                              'new endpoint':('module.exports',"router.get('/orders/latest', seller, async (req, res) => {\n  res.json({ rows: [] })\n})\nmodule.exports")})
        self.breaks('server/orders.js',EXPRESS,{'route':("'/orders/:id'","'/order/:id'"),'method':('router.get','router.post'),'field removed':(', items })',' })'),'field renamed':('name: order.name','title: order.name'),
                                                'status':('404','410'),'condition':('if (!order)','if (!order || order.closed)'),'every request':('const router = express.Router()','const router = express.Router()\nrouter.use(audit)')})
        self.free('src/orders/types.ts',TYPES,{'response field':('  name: string;\n}\nexport class','  name: string;\n  total: number;\n}\nexport class'),'optional field':('notes?: string;','notes?: string;\n  @IsOptional() color?: string;'),'optional filter':('days?: number','days?: number\n  page?: number')})
        self.breaks('src/orders/types.ts',TYPES,{'required field':('notes?: string;','notes?: string;\n  @IsString() color: string;'),'validated without being optional':('notes?: string;','notes?: string;\n  @IsString() color?: string;'),
                                                 'required filter':('days?: number','days?: number\n  page: number'),'now required':('days?: number','days: number'),'removed':('  id: string;\n','')})
        self.breaks('src/orders/schema.ts',"export const order = z.object({ name: z.string() })\n",{'a schema that cannot be compared':('z.string()','z.string().min(3)')})

    def test_fastapi_and_pydantic(self):
        path='app/orders.py'
        self.free(path,FASTAPI,{'comments and documentation':[('"""One order."""','"""One order of the shop."""  # Read only'),('"""Orders of the shop."""','"""Orders."""')],
                                'response field':[('    id: int\n    name: str\n','    id: int\n    name: str\n    total: int\n'),('"name": order.name}','"name": order.name, "total": 3}')],
                                'optional in a request':('notes: str | None = None','notes: str | None = None\n    color: str = ""'),'optional parameter':('lang: str = "es"','lang: str = "es", page: int = 1'),
                                'formatted text':('order = find(order_id)','order = find(order_id)\n    title = f"Order {order_id}"')})
        self.breaks(path,FASTAPI,{'route':('"/orders/{order_id}"','"/order/{order_id}"'),'method':('@router.get','@router.post'),'answer':('response_model=OrderOut','response_model=Order'),
                                  'required in a request':('notes: str | None = None','notes: str | None = None\n    color: str'),'validated field':('notes: str | None = None','notes: str | None = None\n    color: str = Field(...)'),
                                  'now required':('notes: str | None = None','notes: str'),'field removed':('    id: int\n',''),'type':('id: int\n    name','id: str\n    name'),'default':('lang: str = "es"','lang: str = "en"'),
                                  'required parameter':('order_id: int, lang','order_id: int, page: int, lang'),'status':('status_code=404','status_code=410'),'answer without a field':(', "name": order.name',''),
                                  'error for everybody':('router = APIRouter()','router = APIRouter()\n\n@app.exception_handler(ValueError)\ndef failed(request, error):\n    return None')})
        self.breaks('shop/urls.py','urlpatterns = [path("orders/", views.orders)]\n',{'a table of routes':('"orders/", views.orders','"orders/", views.other')})

    def test_what_cannot_be_read_is_a_doubt(self):
        for path,text in (('src/a.java','class A { void a() { '),('src/a.py','def a(:\n'),('src/a.ts','const a = `open'),('src/main.go','package main'),('src/A.kt','class A'),('app/a.rb','x = 1')):
            with self.subTest(path=path):self.assertEqual(lane.compared(backend,path,b'',text.encode()),{'unread':True})
        self.assertEqual(lane.compared(backend,'src/a.py',b'',b'\xff\xfe'),{'unread':True});self.assertEqual(lane.compared(backend,'src/main/resources/application.yaml',b'',b'a: 1'),{})


class DangerTests(ChangeTests):
    def areas(self,path,before,*edits):return self.review(path,before,*edits)['areas']

    def test_dangerous_lines_are_recognized_in_every_language(self):
        java,script,python='src/main/java/shop/Orders.java','src/orders.ts','app/orders.py'
        for area,cases in {
            backend.DATA:[(java,v) for v in ('orders.deleteById(id);','orders.saveAll(rows);','var sql = """\n  update orders\n  set state = 1\n""";','orders.findAll();','jdbc.query("select id from orders", mapper);')]+
                         [(script,v) for v in ('await db.order.updateMany({ data })','await db.$executeRaw`delete from orders`','await pool.query(text)','await Order.deleteMany({})')]+
                         [(python,v) for v in ('Order.objects.filter(open=True).update(open=False)','session.execute(statement)','order.delete()','Order.objects.bulk_create(rows)','cursor.execute("CREATE INDEX a ON b (c)")')],
            backend.LOCKS:[(java,'synchronized (this) { count++; }'),(java,'transactionTemplate.execute(status -> null); TransactionTemplate other;'),(script,'await db.$transaction([a, b])'),(python,'with transaction.atomic():\n    save()'),(python,'rows.select_for_update()'),(script,'await redis.set(key, value)')],
            backend.JOBS:[(java,'events.publishEvent(new Created(id));'),(java,'CompletableFuture.runAsync(task);'),(script,'setInterval(clean, 1000)'),(script,"import { Queue } from 'bullmq'"),(python,'build.delay(1)'),(python,'asyncio.create_task(build())')],
            backend.OUTSIDE:[(java,'RestClient client = RestClient.create();'),(script,"await fetch(url)"),(script,"import axios from 'axios'"),(python,'requests.get(url)'),(python,'subprocess.run(command)'),(java,'Files.delete(path);')],
            backend.JUDGING:[(java,'ChatClient chat;'),(java,'JobIa job = null;'),(script,"import OpenAI from 'openai'"),(python,'prompt = "Judge this order"')],
            backend.SETTINGS:[(java,'@Value("${shop.limit}") int limit;'),(script,'const limit = process.env.LIMIT'),(python,'limit = os.getenv("LIMIT")')],
            lane.ACCESS:[(java,'if (principal.isAdmin()) { open(); } Principal other;'),(java,'var rows = orders.findByOrganizationId(owner);'),(python,'if user.is_staff:\n    open_all()'),(python,'rows = find(tenant_id)')],
            'mensajes automáticos':[(java,'mailer.sendEmail(order);'),(script,'await notifyCustomer(order)'),(python,'send_whatsapp(order)')],'pagos':[(java,'payments.refund(order);'),(python,'total = invoice.total')],
        }.items():
            for path,line in cases:
                with self.subTest(area=area,line=line):
                    before='package shop;\nclass Orders {\n  int a = 1;\n  void run() {\n    //here\n  }\n}\n' if path==java else 'a = 1\n#here\n' if path==python else 'const a = 1\n//here\n'
                    self.assertIn(area,self.areas(path,before,('#here' if path==python else '//here',line)))

    def test_one_write_in_a_loop_is_a_massive_change(self):
        path='src/main/java/shop/Orders.java';before='class Orders {\n  void run() {\n    //here\n  }\n}\n'
        self.assertNotIn(backend.DATA,self.areas(path,before,('//here','orders.save(one);')))
        for text in ('for (Order one : all) { orders.save(one); }','all.forEach(one -> orders.save(one));'):self.assertIn(backend.DATA,self.areas(path,before,('//here',text)))
        self.assertIn(backend.DATA,self.areas('app/orders.py','#here\n',('#here','for one in rows:\n    orders.save(one)')))

    def test_who_may_see_something_is_noticed_without_naming_a_role(self):
        for path,before,edit in (('src/main/java/shop/Orders.java','class Orders {\n  Order one(User me, Order o) {\n    if (!me.canSee(o)) { return null; }\n    return o;\n  }\n}\n',('    if (!me.canSee(o)) { return null; }\n','')),
                                 ('app/orders.py','def one(me, o):\n    return o if belongs_to(me, o) else None\n',(' if belongs_to(me, o) else None',''))):
            with self.subTest(path=path):self.assertIn(lane.ACCESS,self.areas(path,before,edit))

    def test_showing_personal_data_or_a_new_way_to_delete_is_full(self):
        dtos='src/main/java/shop/dto/OrderDtos.java';path='src/main/java/shop/OrdersController.java'
        for field in ('String telefono','LocalDate birthDate','BigDecimal salary','String dni','String buyerPhone'):
            with self.subTest(field=field):self.assertIn(backend.PERSONAL,self.areas(dtos,DTOS,('List<Item> items) { }',f'List<Item> items, {field}) {{ }}')))
        self.assertIn(backend.PERSONAL,self.areas('src/orders.ts','log.info(id)\n',('id','id, buyer.phone')))
        already=DTOS.replace('List<Item> items) { }','List<Item> items, String telefono) { }')
        self.assertNotIn(backend.PERSONAL,self.areas(dtos,already,('String telefono)','String telefono, String color)')))
        self.assertNotIn(backend.PERSONAL,self.areas(dtos,DTOS,('List<Item> items) { }','List<Item> items, String color) { }')))
        for method,wanted in {'Delete':True,'Get':False}.items():
            new=f'''    @{method}Mapping("/{{id}}/old")\n    @PreAuthorize("hasRole('SELLER')")\n    public OrderView old(@PathVariable Long id) {{ return service.old(id); }}\n    @PostMapping\n'''
            with self.subTest(method=method):self.assertEqual(backend.DATA in self.areas(path,CONTROLLER,('    @PostMapping\n',new)),wanted)
        self.assertIn(backend.DATA,self.areas('app/orders.py',FASTAPI,('@router.get(','@router.delete("/orders/{id}")\ndef gone(id: int):\n    return drop(id)\n\n@router.get(')))

    def test_the_whole_file_counts_where_every_line_does(self):
        for area,text in {backend.DATA:'interface Orders extends JpaRepository<Order, Long> {\n  int A = 1;\n}\n',backend.MODEL:'@Entity\nclass Order {\n  int A = 1;\n}\n',backend.JOBS:'class Nightly {\n  int A = 1;\n  @Scheduled(cron = "x")\n  void run() { }\n}\n',
                          backend.SETTINGS:'@Configuration\nclass Web {\n  int A = 1;\n}\n',backend.OUTSIDE:'class Shipping {\n  int A = 1;\n  RestTemplate client;\n}\n'}.items():
            with self.subTest(area=area):self.assertIn(area,self.areas('src/main/java/shop/A.java',text,('A = 1','A = 2')))
        for area,path in {backend.DATA:'src/main/java/shop/OrderRepository.java',backend.MODEL:'app/models.py',backend.JOBS:'src/jobs/clean.ts',backend.JUDGING:'app/agents/seller.py',backend.SETTINGS:'app/settings.py','mensajes automáticos':'src/chat/reply.ts','pagos':'src/prices.ts'}.items():
            with self.subTest(path=path):self.assertIn(area,self.areas(path,'class A { }\n' if path.endswith('java') else 'a = 1\n',*([('{ }','{ int b; }')] if path.endswith('java') else [('1','2')])))

    def test_lines_inside_a_transaction_or_a_long_query_count_with_it(self):
        path='src/main/java/shop/OrdersService.java'
        self.assertIn(backend.LOCKS,self.areas(path,SERVICE,('order.setName(name);','order.setName(name.trim());')))
        self.assertIn(backend.LOCKS,self.areas(path,SERVICE.replace('@Service','@Service\n@Transactional'),('order.name().trim()','order.name().strip()')))
        self.assertIn(backend.LOCKS,self.areas('app/orders.py','with transaction.atomic():\n    a = 1\n',('a = 1','a = 2')))
        self.assertIn(backend.LOCKS,self.areas('src/orders.ts','await db.$transaction(async tx => {\n  const a = 1\n})\n',('a = 1','a = 2')))
        self.assertIn(backend.DATA,self.areas('app/orders.py','sql = """\nselect id\nfrom orders\nwhere open\n"""\n',('where open','where closed')))

    def test_permissions_decide_only_when_they_change(self):
        path='src/main/java/shop/OrdersController.java';guard='''    @PreAuthorize("hasRole('SELLER')")\n    @ResponseStatus'''
        new='    @GetMapping("/latest")\n%s    public List<OrderView> latest() { return service.latest(); }\n    @PostMapping\n'
        for name,edit in {'changed':(guard,guard.replace('SELLER','BUYER')),'removed':(guard,'    @ResponseStatus'),'new endpoint without it':('    @PostMapping\n',new%''),'new endpoint with another one':('    @PostMapping\n',new%'''    @PreAuthorize("permitAll()")\n''')}.items():
            with self.subTest(case=name):self.assertIn(lane.ACCESS,self.areas(path,CONTROLLER,edit))
        self.assertNotIn(lane.ACCESS,self.areas(path,CONTROLLER,('service.one(id)','service.first(id)')))
        self.assertIn(lane.ACCESS,self.areas('server/orders.js',EXPRESS,("'/orders/:id', seller,","'/orders/:id',")))
        self.assertIn(lane.ACCESS,self.areas('server/orders.js',EXPRESS,('module.exports',"router.get('/orders/all', async (req, res) => {\n  res.json({ rows })\n})\nmodule.exports")))
        self.assertIn(lane.ACCESS,self.areas('app/orders.py',FASTAPI,('lang: str = "es"','lang: str = "es", user: User = Depends(get_current_user)')))

    def test_ordinary_code_and_words_that_only_look_alike_are_free(self):
        self.free('src/main/java/shop/Orders.java','package shop;\nclass Orders {\n  int a = 1;\n}\n',{'keywords and counters':('int a = 1;','private int cuenta = 1;\n  protected String payload;\n  int maximumWaiting;\n  String diary;')})
        self.free('src/orders.ts','const a = 1\n',{'a dictionary and a text':('const a = 1',"const seen = new Map()\nconst a = seen.get('one two')\nconst waiting = 'Update your order from here'")})


if __name__=='__main__':unittest.main()
