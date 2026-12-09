package com.edge.orders.service;

import com.edge.orders.domain.OrderLine;
import org.springframework.stereotype.Component;

import java.math.BigDecimal;
import java.util.List;
import java.util.function.Function;

@Component
public class PricingService {

    private static final String TEMPLATE = """
        Total: %s { not code }
        """;

    public <T extends Number> BigDecimal total(List<OrderLine> lines) {
        Function<OrderLine, BigDecimal> price = this::priceOf;
        BigDecimal sum = BigDecimal.ZERO;
        for (OrderLine line : lines) {
            sum = sum.add(price.apply(line));
        }
        return round(sum, 2);
    }

    BigDecimal priceOf(OrderLine line) {
        return line.unitPrice().multiply(BigDecimal.valueOf(line.quantity()));
    }

    private static BigDecimal round(BigDecimal value, int scale) {
        return value.setScale(scale, java.math.RoundingMode.HALF_UP);
    }

    public String[] labels(String... parts) {
        return parts;
    }

    public String format(java.util.Date day) {
        return day.toString();
    }

    public String format(java.sql.Date day) {
        return format(new java.util.Date(day.getTime()));
    }
}
