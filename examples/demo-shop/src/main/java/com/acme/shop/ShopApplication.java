package com.acme.shop;
import org.springframework.boot.autoconfigure.SpringBootApplication;
@SpringBootApplication
@EnableScheduling
public class ShopApplication { public static void main(String[] args){ SpringApplication.run(ShopApplication.class, args); } }
