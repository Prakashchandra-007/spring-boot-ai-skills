package com.acme.shop.loyalty;
import com.acme.shop.order.OrderPlacedEvent;
@Service
@RequiredArgsConstructor
public class LoyaltyService {
    private final LoyaltyAccountRepository accountRepository;

    @EventListener
    public void onOrderPlaced(OrderPlacedEvent event) {
        addPoints(event.customerId(), event.total().intValue() / 100);
    }

    @Transactional
    public void addPoints(Long customerId, int points) {
        LoyaltyAccount acc = accountRepository.findByCustomerId(customerId).orElseGet(() -> new LoyaltyAccount(customerId));
        acc.setPoints(acc.getPoints() + points);
        accountRepository.save(acc);
    }
}
