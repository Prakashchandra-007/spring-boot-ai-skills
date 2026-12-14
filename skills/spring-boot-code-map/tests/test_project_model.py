"""Unit tests for the class index, layer rules and module grouping."""

from __future__ import annotations

import unittest
from typing import Dict

from support import index_of, java

from code_map.class_index import ClassIndex
from code_map.java_parser import ParseOptions, parse_java_file
from code_map.layers import assign_layers, classify, promote_bean_classes
from code_map.model import ProjectClass
from code_map.modules import (
    assign_modules,
    common_package_prefix,
    first_word,
    name_module_keys,
    name_stem,
    title_case,
)


def layer_of(source: str) -> str:
    index = index_of(source)
    project_class = next(iter(index.classes.values()))
    method_annotations = (
        set().union(*(m.annotation_names for m in project_class.methods)) if project_class.methods else set()
    )
    return classify(project_class, method_annotations)


def classes_in(files: Dict[str, str]) -> Dict[str, ProjectClass]:
    """Classes keyed by fqcn, with the build module taken from each file's path."""
    classes: Dict[str, ProjectClass] = {}
    for path, source in files.items():
        build_module = path.split("/src/")[0] if "/src/" in path else "."
        for record in parse_java_file(java(source), path, ParseOptions())["classes"]:
            classes[record["fqcn"]] = ProjectClass(record, build_module)
    return classes


class ClassIndexTest(unittest.TestCase):
    def setUp(self) -> None:
        self.index = index_of(
            "package a; public class Order {}",
            "package b;\nimport a.*;\npublic class Order { class Line {} }",
            "package c;\nimport b.Order;\npublic class UsesB { }",
            "package c; public class Local extends Base implements Api { String name; Order order; }",
            "package c; public class Base { int id; }",
            "package c; public interface Api { void run(); default void run(int times) {} }",
        )

    def test_resolve_prefers_explicit_import_then_package(self) -> None:
        self.assertEqual(self.index.resolve("Order", self.index["c.UsesB"]), "b.Order")
        self.assertEqual(self.index.resolve("a.Order", None), "a.Order")
        self.assertEqual(self.index.resolve("Order[]", self.index["c.Local"]), "a.Order")  # no hint: first found
        self.assertIsNone(self.index.resolve("List<Order>", None))  # the type is List, not a project class
        self.assertEqual(self.index.resolve("Order.Line", None), "b.Order.Line")
        self.assertIsNone(self.index.resolve("String", None))
        self.assertIsNone(self.index.resolve(None, None))

    def test_resolve_through_wildcard_import(self) -> None:
        index = index_of(
            "package x; public class Item {}",
            "package y; public class Item {}",
            "package z;\nimport y.*;\nclass User {}",
        )
        self.assertEqual(index.resolve("Item", index["z.User"]), "y.Item")

    def test_resolve_prefers_a_type_nested_in_the_class_or_its_outer_classes(self) -> None:
        index = index_of(
            "package m; public class AExample { public static class Criteria {} }",
            "package m; public class BExample { public static class Criteria {} class Builder {} }",
        )
        self.assertEqual(index.resolve("Criteria", index["m.BExample"]), "m.BExample.Criteria")
        self.assertEqual(index.resolve("Criteria", index["m.BExample.Builder"]), "m.BExample.Criteria")
        self.assertEqual(index.resolve("Criteria", index["m.AExample"]), "m.AExample.Criteria")

    def test_supertypes_and_implementations(self) -> None:
        local = self.index["c.Local"]
        self.assertEqual((local.superclass, local.interfaces), ("c.Base", ["c.Api"]))
        self.assertEqual(self.index.implementations, {"c.Api": ["c.Local"]})

    def test_fields_are_found_in_superclasses(self) -> None:
        self.assertEqual(self.index.find_field("c.Local", "id")["type"], "int")  # type: ignore[index]
        self.assertIsNone(self.index.find_field("c.Local", "missing"))
        self.assertEqual(self.index.visible_field_types("c.Local"), {"id": "int", "name": "String", "order": "Order"})

    def test_nested_class_sees_outer_fields(self) -> None:
        index = index_of("package p; class Outer { int count; class Inner { String count2; } }")
        self.assertEqual(index.visible_field_types("p.Outer.Inner"), {"count": "int", "count2": "String"})

    def test_find_method_walks_supertypes_and_picks_overload(self) -> None:
        for project_class in self.index.classes.values():
            for method in project_class.methods:
                method.id = method.signature_id()
        self.assertEqual(self.index.find_method("c.Local", "run", 1), "c.Api#run(int)")
        self.assertEqual(self.index.find_method("c.Local", "run", 0), "c.Api#run()")
        self.assertEqual(self.index.find_method("c.Local", "run", -1), "c.Api#run()")
        self.assertIsNone(self.index.find_method("c.Local", "missing", 0))

    def test_superclass_chain_stops_on_cycles(self) -> None:
        index = index_of("package p; class A extends B {}", "package p; class B extends A {}")
        self.assertEqual(index.superclass_chain("p.A"), ["p.A", "p.B"])


class LayerTest(unittest.TestCase):
    CASES = [
        ("@SpringBootApplication class App {}", "app"),
        ("@RestControllerAdvice class Errors {}", "errorhandler"),
        ("@Aspect @Component class Timing {}", "aspect"),
        ("@RestController class OrderController {}", "controller"),
        ("@FeignClient interface Billing {}", "client"),
        ("interface OrderRepository extends JpaRepository<Order, Long> {}", "repository"),
        ("interface OrderDao {}", "repository"),
        ("@Mapper interface OrderMapper {}", "repository"),  # MyBatis mapper
        ("import org.mapstruct.Mapper; @Mapper interface OrderMapper {}", "mapper"),  # MapStruct mapper
        ("@Entity class Order {}", "entity"),
        ("@Configuration class AppConfig {}", "config"),
        ('class Orders { @KafkaListener(topics = "x") void on() {} }', "listener"),
        ("class CleanupJob {}", "scheduler"),
        ('@Service class Cleanup { @Scheduled(cron = "x") void run() {} }', "service"),
        ("class AuthFilter extends OncePerRequestFilter {}", "security"),
        ("class OrderManager {}", "service"),
        ("class PaymentGateway {}", "client"),
        ("class OrderPublisher {}", "client"),
        ("class OrderConverter {}", "mapper"),
        ("class NotFoundException extends RuntimeException {}", "exception"),
        ("@Component class Clock {}", "component"),
        ("@Data class Order {}", "model"),
        ("record Point(int x, int y) {}", "model"),
        ("package com.x.dto; class Thing {}", "model"),
        ("class Thing { int a; int getA() { return a; } }", "model"),
        ("class OrderValidator {}", "component"),
        ("class DateUtils {}", "util"),
        ("@interface Tracked {}", "util"),
        ("class Thing { void work() {} }", "other"),
    ]

    def test_layer_rules(self) -> None:
        for source, expected in self.CASES:
            with self.subTest(source=source):
                self.assertEqual(layer_of(source), expected)

    def test_interface_takes_layer_of_implementation_and_nested_follows_outer(self) -> None:
        index = index_of(
            "package p; interface Pricing {} ",
            "package p; @Service class PricingImpl implements Pricing {}",
            "package p; @Entity class Order { static class Id {} }",
        )
        assign_layers(index)
        self.assertEqual(index["p.Pricing"].layer, "service")
        self.assertEqual(index["p.Order.Id"].layer, "model")

    def test_bean_classes_become_components(self) -> None:
        index = index_of("package p; class Plain { void work() {} }", "package p; @Service class S {}")
        assign_layers(index)
        promote_bean_classes(index, ["p.Plain", "p.S"])
        self.assertEqual((index["p.Plain"].layer, index["p.S"].layer), ("component", "service"))


class ModuleNamingTest(unittest.TestCase):
    def test_helpers(self) -> None:
        self.assertEqual(common_package_prefix(["com.a.x", "com.a.y.z", ""]), "com.a")
        self.assertEqual(common_package_prefix([]), "")
        self.assertEqual(title_case("order_items"), "Order Items")
        self.assertEqual(title_case("orderItems"), "Order Items")
        self.assertEqual(name_stem("DefaultOrderServiceImpl"), "Order")
        self.assertEqual(name_stem("IOrderRepository"), "Order")
        self.assertEqual(name_stem("Service"), "Service")
        self.assertEqual(first_word("OmsOrder"), "Oms")
        self.assertEqual(first_word("HTTPClient"), "HTTP")
        self.assertEqual(first_word("_odd"), "_odd")
        self.assertEqual(first_word(""), "")


class ModuleGroupingTest(unittest.TestCase):
    def test_feature_packages_group_by_package(self) -> None:
        classes = classes_in(
            {
                "src/A.java": "package com.shop; @SpringBootApplication class ShopApplication {}",
                "src/B.java": "package com.shop.order; class OrderService {}",
                "src/C.java": "package com.shop.order.web; class OrderController {}",
                "src/D.java": "package com.shop.payment; class PaymentService {}",
                "src/E.java": "package com.shop.config; @Configuration class AppConfig {}",
                "src/F.java": "package com.shop.service; class InvoiceService {}",
            }
        )
        index = ClassIndex(classes)
        assign_layers(index)
        layout = assign_modules(list(classes.values()), "auto", None)
        self.assertEqual(layout.modes, {".": "package"})
        self.assertEqual(layout.bases, {".": "com.shop"})
        modules = {fqcn: c.module for fqcn, c in classes.items()}
        self.assertEqual(
            modules,
            {
                "com.shop.ShopApplication": "core",
                "com.shop.order.OrderService": "order",
                "com.shop.order.web.OrderController": "order",
                "com.shop.payment.PaymentService": "payment",
                "com.shop.config.AppConfig": "core",
                "com.shop.service.InvoiceService": "invoice",
            },
        )

    def test_layer_packages_group_by_class_name(self) -> None:
        classes = classes_in(
            {
                "src/A.java": "package com.shop.controller; class OrderController {}",
                "src/B.java": "package com.shop.service; class OrderService {}",
                "src/C.java": "package com.shop.service; class PaymentService {}",
                "src/D.java": "package com.shop.repository; class PaymentRepository {}",
                "src/E.java": "package com.shop.util; class DateUtil {}",
            }
        )
        index = ClassIndex(classes)
        assign_layers(index)
        layout = assign_modules(list(classes.values()), "auto", None)
        self.assertEqual(layout.modes, {".": "name"})
        self.assertEqual(sorted(layout.modules), ["core", "order", "payment"])
        self.assertEqual(layout.modules["order"], {"id": "order", "name": "Order", "group": None})

    def test_base_package_is_matched_by_whole_segments(self) -> None:
        classes = classes_in(
            {
                "src/A.java": "package com.acme.shop.order; class OrderService {}",
                "src/B.java": "package com.acme.shopping.cart; class CartService {}",
            }
        )
        assign_modules(list(classes.values()), "package", "com.acme.shop")
        modules = {fqcn: c.module for fqcn, c in classes.items()}
        # com.acme.shopping is outside com.acme.shop, not a module called "ping".
        self.assertEqual(
            modules, {"com.acme.shop.order.OrderService": "order", "com.acme.shopping.cart.CartService": "core"}
        )

    def test_multi_module_ids_include_build_module(self) -> None:
        classes = classes_in(
            {
                "orders/src/A.java": "package o; class OrderService {}",
                "billing/src/B.java": "package b; class BillService {}",
            }
        )
        layout = assign_modules(list(classes.values()), "package", None)
        self.assertEqual(layout.build_modules, ["billing", "orders"])
        self.assertEqual(layout.bases, {"billing": "b", "orders": "o"})
        self.assertEqual(sorted(layout.modules), ["billing/core", "orders/core"])
        forced = assign_modules(list(classes.values()), "package", "o")
        self.assertEqual(forced.bases, {"billing": "o", "orders": "o"})

    def test_name_module_keys_fold_singletons_into_shared(self) -> None:
        classes = list(
            classes_in({"src/A.java": "class OrderController {} class OrderService {} class Lonely {}"}).values()
        )
        self.assertEqual(name_module_keys(classes), {"Order": "Order", "Lonely": "shared"})


if __name__ == "__main__":
    unittest.main()
