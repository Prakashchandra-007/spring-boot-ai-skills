package com.acme.shop.inventory;
import com.acme.shop.order.OrderItem;
@Service
@RequiredArgsConstructor
public class InventoryService {
    private final StockRepository stockRepository;
    @Transactional
    public void reserve(List<OrderItem> items) {
        for (OrderItem item : items) {
            Stock s = stockRepository.findBySku(item.getSku()).orElseThrow(() -> new OutOfStockException(item.getSku()));
            if (s.getAvailable() < item.getQuantity()) throw new OutOfStockException(item.getSku());
            s.setAvailable(s.getAvailable() - item.getQuantity());
            stockRepository.save(s);
        }
    }
    @Transactional
    public void release(List<OrderItem> items) {
        items.forEach(item -> stockRepository.findBySku(item.getSku()).ifPresent(s -> { s.setAvailable(s.getAvailable() + item.getQuantity()); stockRepository.save(s); }));
    }
    public int available(String sku) { return stockRepository.findBySku(sku).map(Stock::getAvailable).orElse(0); }
    public void applyWarehouseCount(String sku, int count) {
        Stock s = stockRepository.findBySku(sku).orElseGet(() -> new Stock(sku));
        s.setAvailable(count);
        stockRepository.save(s);
    }
}
