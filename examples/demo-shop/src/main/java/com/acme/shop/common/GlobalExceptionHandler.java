package com.acme.shop.common;
@RestControllerAdvice
public class GlobalExceptionHandler {
    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<String> badRequest(IllegalArgumentException e) { return ResponseEntity.badRequest().body(e.getMessage()); }
}
