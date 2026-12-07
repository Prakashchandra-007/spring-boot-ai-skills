package com.acme.shop.order;
public class DefaultPriceCalculator implements PriceCalculator {
    private final BigDecimal taxRate;
    public DefaultPriceCalculator(BigDecimal taxRate) { this.taxRate = taxRate; }
    @Override
    public BigDecimal total(List<OrderItem> items) {
        BigDecimal net = items.stream().map(i -> i.getPrice().multiply(BigDecimal.valueOf(i.getQuantity()))).reduce(BigDecimal.ZERO, BigDecimal::add);
        return net.add(net.multiply(taxRate));
    }
}
