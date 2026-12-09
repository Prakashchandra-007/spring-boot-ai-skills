package com.edge.orders.domain;

public enum OrderStatus {
    NEW("n") {
        @Override
        public boolean isFinal() { return false; }
    },
    CANCELLED("c") {
        @Override
        public boolean isFinal() { return true; }
    };

    private final String code;

    OrderStatus(String code) {
        this.code = code;
    }

    public abstract boolean isFinal();

    public String code() {
        return code;
    }
}
