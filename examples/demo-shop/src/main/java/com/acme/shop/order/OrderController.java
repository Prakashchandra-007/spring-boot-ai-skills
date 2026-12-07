package com.acme.shop.order;
import javax.validation.Valid;
import org.springframework.web.bind.annotation.*;
@RestController
@RequestMapping("/api/orders")
@RequiredArgsConstructor
public class OrderController {
    private final OrderService orderService;

    /** Places a new order for the logged-in customer. */
    @PostMapping
    public ResponseEntity<OrderResponse> placeOrder(@Valid @RequestBody PlaceOrderRequest request) {
        Order order = orderService.placeOrder(request);
        return ResponseEntity.ok(OrderResponse.from(order));
    }

    @GetMapping("/{id}")
    public OrderResponse getOrder(@PathVariable Long id) {
        return OrderResponse.from(orderService.getOrder(id));
    }

    @PutMapping(value = "/{id}/cancel")
    @PreAuthorize("hasRole('CUSTOMER')")
    public void cancel(@PathVariable("id") Long id) {
        orderService.cancelOrder(id, "Cancelled by customer");
    }
}
