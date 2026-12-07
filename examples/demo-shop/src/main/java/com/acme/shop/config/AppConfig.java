package com.acme.shop.config;
import com.acme.shop.order.PriceCalculator;
import com.acme.shop.order.DefaultPriceCalculator;
@Configuration
public class AppConfig {
    @Bean
    public RestTemplate restTemplate() { return new RestTemplate(); }

    @Bean
    public PriceCalculator priceCalculator() { return new DefaultPriceCalculator(BigDecimal.valueOf(0.18)); }
}
