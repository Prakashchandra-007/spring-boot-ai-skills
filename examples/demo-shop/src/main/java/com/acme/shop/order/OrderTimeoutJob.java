package com.acme.shop.order;
@Component
@RequiredArgsConstructor
@Slf4j
public class OrderTimeoutJob {
    private final OrderService orderService;
    @Scheduled(fixedRate = 900000)
    public void cancelUnpaid() {
        int n = orderService.cancelUnpaidOrders();
        log.info("Cancelled {} unpaid orders", n);
    }
}
