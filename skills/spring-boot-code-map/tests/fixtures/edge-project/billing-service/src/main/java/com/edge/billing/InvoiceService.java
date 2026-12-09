package com.edge.billing;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

@Service
public class InvoiceService {
    private final JdbcTemplate jdbc;

    public InvoiceService(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public String create(Long orderId) {
        jdbc.update("insert into invoice(order_id) values (?)", orderId);
        return "INV-" + orderId;
    }
}
