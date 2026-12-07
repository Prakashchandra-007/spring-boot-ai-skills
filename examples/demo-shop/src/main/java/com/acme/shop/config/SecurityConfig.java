package com.acme.shop.config;
@Configuration
@EnableWebSecurity
public class SecurityConfig {
    @Bean
    public SecurityFilterChain filterChain(HttpSecurity http) throws Exception {
        return http.csrf().disable().authorizeRequests().antMatchers("/api/payments/webhook").permitAll().anyRequest().authenticated().and().build();
    }
}
