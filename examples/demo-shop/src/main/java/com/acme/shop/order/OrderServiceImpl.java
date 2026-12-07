package com.acme.shop.order;
import com.acme.shop.customer.Customer;
import com.acme.shop.customer.CustomerService;
import com.acme.shop.inventory.InventoryService;
import com.acme.shop.payment.PaymentResult;
import com.acme.shop.payment.PaymentService;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import com.acme.shop.common.Audited;

@Service
@RequiredArgsConstructor
public class OrderServiceImpl implements OrderService {
    private final OrderRepository orderRepository;
    private final InventoryService inventoryService;
    private final PaymentService paymentService;
    private final CustomerService customerService;
    private final OrderEventPublisher eventPublisher;
    private final OrderValidator validator;
    private final PriceCalculator priceCalculator;
    private final ApplicationEventPublisher applicationEvents;

    @Override
    @Transactional
    public Order placeOrder(PlaceOrderRequest request) {
        validator.validate(request);
        Customer customer = customerService.getCustomer(request.getCustomerId());
        inventoryService.reserve(request.getItems());
        PaymentResult result = paymentService.charge(customer, calculateTotal(request));
        if (!result.isSuccess()) {
            inventoryService.release(request.getItems());
            throw new PaymentFailedException("Payment declined: " + result.getReason());
        }
        Order order = orderRepository.save(toEntity(request, customer));
        eventPublisher.orderPlaced(order);
        applicationEvents.publishEvent(new OrderPlacedEvent(order.getId(), customer.getId(), calculateTotal(request)));
        return order;
    }

    @Override
    public Order getOrder(Long id) {
        return orderRepository.findById(id).orElseThrow(() -> new OrderNotFoundException(id));
    }

    @Override
    @Transactional
    @Audited(action = "CANCEL_ORDER")
    public void cancelOrder(Long id, String reason) {
        Order order = getOrder(id);
        if (order.getStatus() == OrderStatus.PAID) {
            paymentService.refund(order.getPaymentId());
        }
        inventoryService.release(order.getItems());
        order.setStatus(OrderStatus.CANCELLED);
        orderRepository.save(order);
        eventPublisher.orderCancelled(order, reason);
    }

    @Override
    public int cancelUnpaidOrders() {
        List<Order> stale = orderRepository.findByStatusAndCreatedAtBefore(OrderStatus.PENDING_PAYMENT, LocalDateTime.now().minusMinutes(30));
        stale.forEach(o -> cancelOrder(o.getId(), "Not paid within 30 minutes"));
        return stale.size();
    }

    private BigDecimal calculateTotal(PlaceOrderRequest request) {
        return priceCalculator.total(request.getItems());
    }

    private Order toEntity(PlaceOrderRequest request, Customer customer) {
        Order o = new Order();
        o.setCustomerId(customer.getId());
        o.setItems(request.getItems());
        o.setStatus(OrderStatus.PAID);
        return o;
    }
}
