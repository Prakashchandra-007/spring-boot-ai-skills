"""Unit tests for Spring wiring (beans, values), call resolution, entry points, cross links and aspects."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from typing import Any, Dict

from support import index_of, project_model

from code_map import aspects
from code_map.aspects import PointcutMatcher, glob_pattern, split_operators, type_pattern
from code_map.cross_links import link_feign_clients, normalise_path
from code_map.entry_points import EntryPointReader, feign_service_name, feign_target
from code_map.scanner import build_output
from code_map.spring_wiring import BeanRegistry, ValueResolver, bean_type_fqcn, default_bean_name

ORDERS = {
    "src/main/resources/application.yml": "app:\n  topic: orders.v1\n",
    "src/main/java/p/Topics.java": """
        package p;
        public class Topics { public static final String ORDERS = "${app.topic}"; }
    """,
    "src/main/java/p/OrderService.java": """
        package p;
        public interface OrderService { void place(Long id); }
    """,
    "src/main/java/p/StandardOrders.java": """
        package p;
        @Service @Primary
        public class StandardOrders implements OrderService {
            private final KafkaTemplate<String, String> kafka;
            private final OrderRepository repository;
            @Transactional
            public void place(Long id) { repository.save(id); kafka.send(Topics.ORDERS, "x"); }
            public void placeTwice(Long id) { place(id); this.place(id); }
        }
    """,
    "src/main/java/p/ExpressOrders.java": """
        package p;
        @Service("express")
        public class ExpressOrders implements OrderService {
            public void place(Long id) { }
        }
    """,
    "src/main/java/p/OrderRepository.java": """
        package p;
        public interface OrderRepository extends JpaRepository<Order, Long> { }
    """,
    "src/main/java/p/OrderController.java": """
        package p;
        @RestController
        @RequestMapping(path = "/orders")
        public class OrderController {
            private OrderService orderService;
            @Qualifier("express") private OrderService express;
            private OrderService unknown;
            @PostMapping public void create() { orderService.place(1L); }
            @PostMapping("/express") public void fast() { express.place(1L); }
            @GetMapping(Topics.ORDERS) public void topic() { }
        }
    """,
    "src/main/java/p/Listener.java": """
        package p;
        @Component
        public class Listener {
            @KafkaListener(topics = Topics.ORDERS) public void on(String message) { }
            @Scheduled(fixedDelay = 5000) public void tick() { }
            @EventListener public void onPlaced(OrderPlaced event) { }
        }
    """,
    "src/main/java/p/Config.java": """
        package p;
        @Configuration
        public class Config {
            @Bean(name = "clock") @Primary public Clock clock() { return new SystemClock(); }
        }
    """,
    "src/main/java/p/Clock.java": "package p;\npublic interface Clock {}",
    "src/main/java/p/SystemClock.java": "package p;\npublic class SystemClock implements Clock {}",
}


def calls_of(methods: Dict[str, Any], method_id: str) -> list:
    return [
        (call["to"], {k: v for k, v in call.items() if k not in ("to", "line")}) for call in methods[method_id]["calls"]
    ]


class SpringWiringTest(unittest.TestCase):
    def test_default_bean_name(self) -> None:
        self.assertEqual(default_bean_name("OrderService"), "orderService")
        self.assertEqual(default_bean_name("URLParser"), "URLParser")
        self.assertEqual(default_bean_name("A"), "a")

    def test_beans_primary_and_bean_methods(self) -> None:
        with project_model(ORDERS) as model:
            beans = model.beans
            self.assertEqual(beans.names["express"], "p.ExpressOrders")
            self.assertEqual(beans.names["standardOrders"], "p.StandardOrders")
            self.assertEqual(beans.names["clock"], "p.SystemClock")
            self.assertEqual(beans.created_by, {"p.SystemClock": ["p.Config#clock()"]})
            self.assertEqual(beans.primary, {"p.StandardOrders", "p.SystemClock"})
            self.assertEqual(model.index["p.SystemClock"].layer, "component")

    def test_pick_implementations(self) -> None:
        with project_model(ORDERS) as model:
            pick = model.beans.pick_implementations
            self.assertEqual(pick("p.OrderService", "p.OrderController", "express"), (["p.ExpressOrders"], False))
            self.assertEqual(pick("p.OrderService", "p.OrderController", "unknown"), (["p.StandardOrders"], False))
            model.beans.primary.clear()
            self.assertEqual(
                pick("p.OrderService", "p.OrderController", "unknown"), (["p.ExpressOrders", "p.StandardOrders"], True)
            )  # file order

    def test_actuator_beans_decide_the_implementation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            beans_file = os.path.join(tmp, "beans.json")
            with open(beans_file, "w") as handle:
                json.dump(
                    {
                        "contexts": {
                            "app": {
                                "beans": {
                                    "orderController": {"type": "p.OrderController", "dependencies": ["express"]},
                                    "express": {"type": "p.ExpressOrders$$SpringCGLIB$$0"},
                                }
                            }
                        }
                    },
                    handle,
                )
            with project_model(ORDERS) as model:
                registry = BeanRegistry(model.index)
                registry.load_actuator_beans(beans_file)
                self.assertEqual(
                    registry.dependencies, {"p.OrderController": {"p.ExpressOrders"}, "p.ExpressOrders": set()}
                )
                self.assertEqual(
                    registry.pick_implementations("p.OrderService", "p.OrderController", "unknown"),
                    (["p.ExpressOrders"], False),
                )
            registry.load_actuator_beans(os.path.join(tmp, "missing.json"))  # warns, does not raise

    def test_actuator_bean_types_of_nested_classes(self) -> None:
        self.assertEqual(bean_type_fqcn("p.Config$SystemClock"), "p.Config.SystemClock")
        self.assertEqual(bean_type_fqcn("p.Config$SystemClock$$SpringCGLIB$$0"), "p.Config.SystemClock")
        self.assertEqual(bean_type_fqcn(None), "")

    def test_value_resolver(self) -> None:
        index = index_of(
            'package p; public class Topics { public static final String A = "a-${env:dev}"; }',
            'package q; class Uses { static final String LOCAL = "local"; @Value("${queue}") String queue; }',
            'package r; interface Names { String B = "b"; }',
            'package r; class Holder { private String topic = "orders"; }',
        )
        values = ValueResolver(index, {"queue": "audit"})
        uses = index["q.Uses"]
        self.assertEqual(values.resolve('"plain"', uses), "plain")
        self.assertEqual(values.resolve("Topics.A", uses), "a-dev")
        self.assertEqual(values.resolve("LOCAL", uses), "local")
        self.assertEqual(values.resolve("queue", uses), "audit")
        self.assertEqual(values.resolve("A", None), "a-dev")  # unique constant name
        self.assertEqual(values.resolve("B", None), "b")  # interface fields are constants too
        self.assertIsNone(values.resolve("topic", uses))  # an instance field in another class is not
        self.assertEqual(values.resolve('"${missing}"', uses), "${missing}")
        self.assertEqual(values.resolve('"${missing:${queue}}"', uses), "audit")  # nested default
        self.assertEqual(values.resolve('"${missing:${other:x}}-${queue"', uses), "x-${queue")
        self.assertIsNone(values.resolve("Unknown.X", uses))
        self.assertIsNone(values.resolve("a + b", uses))
        self.assertIsNone(values.resolve(None, uses))

    def test_placeholders_inside_property_values(self) -> None:
        properties = {"env": "prod", "prod.url": "http://${host}:8080", "host": "shop", "loop": "${loop}"}
        values = ValueResolver(index_of("package p; class A {}"), properties)
        self.assertEqual(values.resolve('"${${env}.url}"', None), "http://shop:8080")
        self.assertEqual(values.resolve('"${missing:http://h:1}"', None), "http://h:1")  # only the first : splits
        self.assertEqual(values.resolve('"${loop}"', None), "${loop}")  # a cycle stops instead of recursing forever


class CallGraphTest(unittest.TestCase):
    def test_calls_are_resolved_and_routed(self) -> None:
        with project_model(ORDERS) as model:
            methods = build_output(model).methods
        self.assertEqual(calls_of(methods, "p.OrderController#create()"), [("p.StandardOrders#place(Long)", {})])
        self.assertEqual(calls_of(methods, "p.OrderController#fast()"), [("p.ExpressOrders#place(Long)", {})])
        self.assertEqual(
            calls_of(methods, "p.StandardOrders#place(Long)"),
            [("p.OrderRepository#save(*)", {}), ("p.Listener#on(String)", {"via": "kafka", "topic": "orders.v1"})],
        )
        self.assertTrue(methods["p.OrderRepository#save(*)"]["builtin"])
        # Same-class calls bypass the @Transactional proxy; the call is recorded once.
        self.assertEqual(
            calls_of(methods, "p.StandardOrders#placeTwice(Long)"),
            [("p.StandardOrders#place(Long)", {"selfCall": ["Transactional"]})],
        )

    def test_calls_to_inherited_proxied_methods_are_self_calls(self) -> None:
        files = {
            "src/main/java/p/Base.java": """
                package p;
                public abstract class Base { @Transactional public void save() { } }
            """,
            "src/main/java/p/Child.java": """
                package p;
                @Service public class Child extends Base {
                    private Child other;
                    public void run() { save(); }
                    public void viaOther() { other.save(); }
                }
            """,
        }
        with project_model(files) as model:
            methods = build_output(model).methods
        self.assertEqual(calls_of(methods, "p.Child#run()"), [("p.Base#save()", {"selfCall": ["Transactional"]})])
        self.assertEqual(calls_of(methods, "p.Child#viaOther()"), [("p.Base#save()", {})])

    def test_super_and_inherited_calls_skip_the_proxy_and_aspects(self) -> None:
        files = {
            "src/main/java/p/Base.java": """
                package p;
                @Component public class Base { @Transactional public void save() { } }
            """,
            "src/main/java/p/Child.java": """
                package p;
                @Service public class Child extends Base {
                    private Child other;
                    public void run() { save(); }
                    public void viaSuper() { super.save(); }
                    public void viaOther() { other.save(); }
                }
            """,
            "src/main/java/p/Audit.java": """
                package p;
                @Aspect @Component public class Audit { @Before("execution(* p.Base.save(..))") public void audit() { } }
            """,
        }
        with project_model(files) as model:
            methods = build_output(model).methods
        skipped = {"selfCall": ["Transactional", "aspect"]}
        self.assertEqual(calls_of(methods, "p.Child#run()"), [("p.Base#save()", skipped)])
        self.assertEqual(calls_of(methods, "p.Child#viaSuper()"), [("p.Base#save()", skipped)])
        self.assertEqual(calls_of(methods, "p.Child#viaOther()"), [("p.Base#save()", {})])

    def test_calls_on_call_results_follow_return_types(self) -> None:
        files = {
            "src/main/java/p/Order.java": """
                package p;
                public class Order { public Total total() { return null; } public Optional<Order> copy() { return null; } }
            """,
            "src/main/java/p/Total.java": "package p;\npublic class Total { public long cents() { return 0; } }",
            "src/main/java/p/Shop.java": """
                package p;
                @Service public class Shop {
                    private OrderRepository repository;
                    private WebClient web;
                    public Order load(Long id) { return null; }
                    public long price(Long id) { return load(id).total().cents(); }
                    public void other(Long id) { repository.findById(id).orElseThrow(); new Order().total(); }
                    public void remote() { web.get().uri("/x").retrieve(); }
                    public void unknownStep(Order order) { order.copy().get().total(); }
                    class Helper { long fromOuter(Long id) { return load(id).total().cents(); } }
                }
            """,
            "src/main/java/p/OrderRepository.java": """
                package p;
                public interface OrderRepository extends JpaRepository<Order, Long> { }
            """,
        }
        with project_model(files) as model:
            methods = build_output(model).methods
        self.assertEqual(
            calls_of(methods, "p.Shop#price(Long)"),
            [("p.Shop#load(Long)", {}), ("p.Order#total()", {}), ("p.Total#cents()", {})],
        )
        # The repository method is inherited from Spring Data, so what it returns is not known.
        self.assertEqual(
            calls_of(methods, "p.Shop#other(Long)"), [("p.OrderRepository#findById(*)", {}), ("p.Order#total()", {})]
        )
        # A chain on an outside client stays one outside call.
        self.assertEqual([call["call"] for call in methods["p.Shop#remote()"]["ext"]], ["get"])
        # A chain that starts with a bare call in a nested class can start in the outer class.
        self.assertEqual(
            calls_of(methods, "p.Shop.Helper#fromOuter(Long)"),
            [("p.Shop#load(Long)", {}), ("p.Order#total()", {}), ("p.Total#cents()", {})],
        )
        # Optional<Order>.get() is not a project method, so the chain stops there.
        self.assertEqual(calls_of(methods, "p.Shop#unknownStep(Order)"), [("p.Order#copy()", {})])

    def test_outside_system_calls(self) -> None:
        with project_model(ORDERS) as model:
            methods = build_output(model).methods
        kafka = methods["p.StandardOrders#place(Long)"]["ext"]
        self.assertEqual(
            kafka,
            [
                {
                    "kind": "kafka",
                    "type": "KafkaTemplate",
                    "call": "send",
                    "target": "orders.v1",
                    "line": 7,
                    "linked": True,
                }
            ],
        )

    def test_unresolved_guess_is_marked_maybe(self) -> None:
        files = dict(ORDERS)
        files["src/main/java/p/StandardOrders.java"] = files["src/main/java/p/StandardOrders.java"].replace(
            "@Primary", ""
        )
        with project_model(files) as model:
            methods = build_output(model).methods
        self.assertEqual(
            calls_of(methods, "p.OrderController#create()"),
            [
                ("p.ExpressOrders#place(Long)", {"maybe": True, "of": 2}),
                ("p.StandardOrders#place(Long)", {"maybe": True, "of": 2}),
            ],
        )


class EntryPointTest(unittest.TestCase):
    def test_endpoints_and_triggers(self) -> None:
        with project_model(ORDERS) as model:
            methods = build_output(model).methods
        self.assertEqual(methods["p.OrderController#create()"]["endpoint"], {"verb": "POST", "path": "/orders"})
        self.assertEqual(methods["p.OrderController#fast()"]["endpoint"], {"verb": "POST", "path": "/orders/express"})
        self.assertEqual(methods["p.OrderController#topic()"]["endpoint"], {"verb": "GET", "path": "/orders/orders.v1"})
        self.assertEqual(
            methods["p.Listener#on(String)"]["trigger"], {"kind": "kafka", "detail": "orders.v1 (Topics.ORDERS)"}
        )
        self.assertEqual(methods["p.Listener#tick()"]["trigger"], {"kind": "scheduled", "detail": "fixedDelay = 5000"})
        self.assertEqual(
            methods["p.Listener#onPlaced(OrderPlaced)"]["trigger"], {"kind": "event", "detail": "OrderPlaced"}
        )

    def test_schedule_values_are_resolved(self) -> None:
        index = index_of(
            """package p;
            class Jobs {
                static final String NIGHTLY = "0 0 2 * * *";
                @Scheduled(cron = "${jobs.cleanup:0 0 3 * * *}") void cleanup() {}
                @Scheduled(cron = NIGHTLY) void nightly() {}
                @Scheduled(fixedRateString = "${jobs.rate}") void poll() {}
                @Scheduled(fixedRate = 5, timeUnit = TimeUnit.SECONDS) void tick() {}
                @Scheduled(initialDelay = 5) void other() {}
            }"""
        )
        reader = EntryPointReader(ValueResolver(index, {"jobs.rate": "60000"}))
        jobs = index["p.Jobs"]
        details = [reader.trigger(jobs, method)["detail"] for method in jobs.methods]  # type: ignore[index]
        self.assertEqual(
            details,
            [
                "cron = 0 0 3 * * *",
                "cron = 0 0 2 * * *",
                "fixedRateString = 60000",
                "fixedRate = 5, timeUnit = TimeUnit.SECONDS",
                "initialDelay = 5",
            ],
        )

    def test_endpoint_with_several_paths_lists_them_all(self) -> None:
        index = index_of(
            """package p;
            @RestController @RequestMapping({"/v1", "/v2/"})
            class C { @GetMapping({"/a", "b"}) void get() {} @PostMapping void post() {} }"""
        )
        reader = EntryPointReader(ValueResolver(index, {}))
        owner = index["p.C"]
        get, post = owner.methods
        self.assertEqual(reader.endpoint(owner, get), {"verb": "GET", "path": "/v1/a, /v1/b, /v2/a, /v2/b"})
        self.assertEqual(reader.endpoint(owner, post), {"verb": "POST", "path": "/v1, /v2"})

    def test_request_mapping_with_several_verbs_lists_them_all(self) -> None:
        index = index_of(
            """package p;
            @RestController
            class C {
                @RequestMapping(path = "/s", method = {RequestMethod.GET, RequestMethod.POST, RequestMethod.GET})
                void both() {}
                @RequestMapping(value = "/one", method = RequestMethod.PUT) void one() {}
                @RequestMapping("/any") void any() {}
            }"""
        )
        reader = EntryPointReader(ValueResolver(index, {}))
        owner = index["p.C"]
        both, one, any_verb = owner.methods
        self.assertEqual(reader.endpoint(owner, both), {"verb": "GET, POST", "path": "/s"})
        self.assertEqual(reader.endpoint(owner, one), {"verb": "PUT", "path": "/one"})
        self.assertEqual(reader.endpoint(owner, any_verb), {"verb": "ANY", "path": "/any"})

    def test_mapping_path_forms(self) -> None:
        index = index_of('package p; class C { static final String P = "/p"; }')
        reader = EntryPointReader(ValueResolver(index, {"prefix": "/api"}))
        owner = index["p.C"]
        self.assertEqual(reader.mapping_paths(owner, '"/a"'), ["/a"])
        self.assertEqual(reader.mapping_paths(owner, 'value = {"/a", "/b"}'), ["/a", "/b"])
        self.assertEqual(reader.mapping_paths(owner, 'path = "${prefix}/x", produces = "json"'), ["/api/x"])
        self.assertEqual(reader.mapping_paths(owner, "P"), ["/p"])
        self.assertEqual(reader.mapping_paths(owner, "UNKNOWN"), ["UNKNOWN"])
        self.assertEqual(reader.mapping_paths(owner, 'produces = "json"'), [""])
        self.assertEqual(reader.mapping_paths(owner, ""), [""])

    def test_feign_target(self) -> None:
        index = index_of(
            'package p; @FeignClient(name = "billing", url = "${billing.url}") interface B {}',
            'package p; @FeignClient("stock") interface S {}',
            "package p; interface N {}",
        )
        self.assertEqual(feign_target(index["p.B"]), "${billing.url}")
        self.assertEqual(
            feign_target(index["p.B"], ValueResolver(index, {"billing.url": "http://billing"})), "http://billing"
        )
        self.assertEqual(feign_target(index["p.S"]), "stock")
        self.assertIsNone(feign_target(index["p.N"]))
        self.assertEqual(
            [feign_service_name(index[name]) for name in ("p.B", "p.S", "p.N")], ["billing", "stock", None]
        )

    def test_feign_service_name_without_a_name(self) -> None:
        index = index_of('package p; @FeignClient(url = "http://x") interface U {}')
        self.assertEqual(feign_service_name(index["p.U"]), "")
        self.assertEqual(feign_target(index["p.U"]), "http://x")


class CrossLinkTest(unittest.TestCase):
    def test_normalise_path(self) -> None:
        self.assertEqual(normalise_path("/orders/{id}/"), "/orders/{}")
        self.assertEqual(normalise_path(""), "/")

    def test_feign_client_links_to_controller_in_named_service(self) -> None:
        classes = {"C": {"group": "billing"}, "F": {"group": "orders", "feign": "billing"}}
        methods: Dict[str, Any] = {
            "C#create": {
                "cls": "C",
                "endpoint": {"verb": "POST", "path": "/invoices/{orderId}"},
                "calls": [],
                "line": 1,
            },
            "F#call": {"cls": "F", "outbound": {"verb": "POST", "path": "/invoices/{id}"}, "calls": [], "line": 9},
        }
        self.assertEqual(link_feign_clients(classes, methods), 1)
        self.assertEqual(methods["F#call"]["calls"], [{"to": "C#create", "line": 9, "remote": True}])

    def test_feign_client_matches_any_of_several_verbs(self) -> None:
        classes = {"C": {"group": "billing"}, "F": {"group": "orders", "feign": "billing"}}
        methods: Dict[str, Any] = {
            "C#get": {"cls": "C", "endpoint": {"verb": "GET", "path": "/invoices"}, "calls": [], "line": 1},
            "C#search": {"cls": "C", "endpoint": {"verb": "GET, POST", "path": "/search"}, "calls": [], "line": 1},
            "F#search": {"cls": "F", "outbound": {"verb": "POST", "path": "/search"}, "calls": [], "line": 9},
            "F#list": {"cls": "F", "outbound": {"verb": "POST, GET", "path": "/invoices"}, "calls": [], "line": 9},
        }
        self.assertEqual(link_feign_clients(classes, methods), 2)
        self.assertEqual(methods["F#search"]["calls"], [{"to": "C#search", "line": 9, "remote": True}])
        self.assertEqual(methods["F#list"]["calls"], [{"to": "C#get", "line": 9, "remote": True}])

    def test_feign_client_with_a_url_still_prefers_its_named_service(self) -> None:
        classes = {
            "C": {"group": "billing"},
            "O": {"group": "other"},
            "F": {"group": "orders", "feign": "http://billing.internal"},
        }
        methods: Dict[str, Any] = {
            "O#create": {"cls": "O", "endpoint": {"verb": "POST", "path": "/invoices/{id}"}, "calls": [], "line": 1},
            "C#create": {"cls": "C", "endpoint": {"verb": "POST", "path": "/invoices/{id}"}, "calls": [], "line": 1},
            "F#call": {"cls": "F", "outbound": {"verb": "POST", "path": "/invoices/{id}"}, "calls": [], "line": 9},
        }
        self.assertEqual(link_feign_clients(classes, methods, {"F": "billing"}), 1)
        self.assertEqual(methods["F#call"]["calls"], [{"to": "C#create", "line": 9, "remote": True}])

    def test_event_reaches_listeners_of_superclass(self) -> None:
        files = {
            "src/main/java/p/Base.java": "package p;\npublic class Base {}",
            "src/main/java/p/Placed.java": "package p;\npublic class Placed extends Base {}",
            "src/main/java/p/Publisher.java": """
                package p;
                @Component public class Publisher {
                    private ApplicationEventPublisher events;
                    public void go() { Placed event = new Placed(); events.publishEvent(event); }
                }
            """,
            "src/main/java/p/Listeners.java": """
                package p;
                @Component public class Listeners {
                    @EventListener(Base.class) public void any() { }
                    @EventListener public void placed(Placed event) { }
                }
            """,
        }
        with project_model(files) as model:
            output = build_output(model)
        targets = [call["to"] for call in output.methods["p.Publisher#go()"]["calls"]]
        self.assertEqual(targets, ["p.Listeners#placed(Placed)", "p.Listeners#any()"])
        self.assertEqual(output.links["messaging"], 2)


class AspectTest(unittest.TestCase):
    FILES = {
        "src/main/java/p/Tracked.java": "package p;\npublic @interface Tracked {}",
        "src/main/java/p/svc/OrderService.java": """
            package p.svc;
            @Service public class OrderService {
                public void place() { audit(); }
                @Tracked public void audit() { }
                void packagePrivate() { }
                private void hidden() { }
            }
        """,
        "src/main/java/p/Timing.java": """
            package p;
            @Aspect @Component public class Timing {
                @Pointcut("execution(public * p.svc..*Service.*(..))") public void services() { }
                @Around("services() && args(x)") public Object time() { return null; }
                @Before("@annotation(tracked)") public void track(Tracked tracked) { }
                @After("bean(order*) || within(p.svc.*)") public void after() { }
                @AfterThrowing("!within(p..*)") public void never() { }
            }
        """,
    }

    def test_helpers(self) -> None:
        self.assertEqual(
            split_operators("a() && (b() || c()) and d()", ("&&", " and ")), ["a()", "(b() || c())", "d()"]
        )
        self.assertTrue(type_pattern("com..*Service").match("com.acme.x.OrderService"))
        self.assertFalse(type_pattern("com.*Service").match("com.acme.OrderService"))
        self.assertTrue(type_pattern("*").match("anything"))
        self.assertTrue(glob_pattern("order*").match("orderService"))

    def test_advice_matching(self) -> None:
        with project_model(self.FILES) as model:
            output = build_output(model)
        methods = output.methods
        self.assertEqual(
            methods["p.Timing#time()"]["advisesSample"], ["p.svc.OrderService#audit()", "p.svc.OrderService#place()"]
        )
        self.assertEqual(methods["p.Timing#track(Tracked)"]["advisesSample"], ["p.svc.OrderService#audit()"])
        self.assertEqual(methods["p.Timing#after()"]["advises"], 3)
        self.assertNotIn("advises", methods["p.Timing#never()"])
        self.assertEqual(len(methods["p.svc.OrderService#audit()"]["advisedBy"]), 3)
        self.assertEqual((output.advice_count, output.advised_count), (4, 3))
        # place() calls audit() on itself, so the aspects around audit() do not run for that call.
        self.assertEqual(methods["p.svc.OrderService#place()"]["calls"][0]["selfCall"], ["aspect"])

    def test_execution_with_an_annotation_needs_that_annotation(self) -> None:
        with project_model(self.FILES) as model:
            targets = aspects.find_advice_targets(model.index, model.beans.names_of(), set())
        matcher = PointcutMatcher(targets, {})
        self.assertEqual(
            matcher.matches("execution(@p.Tracked * *(..))", "p.Timing", {}), {"p.svc.OrderService#audit()"}
        )
        self.assertEqual(
            matcher.matches("execution(* p.svc.*.*(..))", "p.Timing", {}),
            {"p.svc.OrderService#audit()", "p.svc.OrderService#place()", "p.svc.OrderService#packagePrivate()"},
        )

    def test_execution_with_dots_before_the_method_name_covers_sub_packages(self) -> None:
        # Checked against AspectJ 1.9.22's own matcher: "p..*(..)" is every method in p and below it.
        with project_model(self.FILES) as model:
            targets = aspects.find_advice_targets(model.index, model.beans.names_of(), set())
        matcher = PointcutMatcher(targets, {})
        service = {"p.svc.OrderService#audit()", "p.svc.OrderService#place()", "p.svc.OrderService#packagePrivate()"}
        self.assertEqual(matcher.matches("execution(* p..*(..))", "p.Timing", {}), service)
        self.assertEqual(matcher.matches("execution(* p.svc..*(..))", "p.Timing", {}), service)
        self.assertEqual(matcher.matches("execution(* p.svc.OrderService..*(..))", "p.Timing", {}), service)
        self.assertEqual(
            matcher.matches("execution(* p.svc..aud*(..))", "p.Timing", {}), {"p.svc.OrderService#audit()"}
        )
        self.assertEqual(matcher.matches("execution(* p.sv..*(..))", "p.Timing", {}), set())
        self.assertEqual(matcher.matches("execution(* q..*(..))", "p.Timing", {}), set())

    def test_unknown_pointcut_matches_nothing(self) -> None:
        matcher = PointcutMatcher([], {})
        self.assertIsNone(matcher.matches("missing()", "p.A", {}))
        self.assertIsNone(matcher.matches("args(x)", "p.A", {}))
        self.assertIsNone(matcher.matches("", "p.A", {}))

    def test_apply_aspects_without_aspects(self) -> None:
        with project_model({"src/main/java/A.java": "class A {}"}) as model:
            self.assertEqual(aspects.apply_aspects(model.index, {}, set(), {}), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
