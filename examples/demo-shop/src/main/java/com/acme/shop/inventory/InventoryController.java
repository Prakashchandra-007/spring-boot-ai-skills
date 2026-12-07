package com.acme.shop.inventory;
@RestController
@RequestMapping("/api/inventory")
public class InventoryController {
    @Autowired private InventoryService inventoryService;
    @GetMapping("/{sku}")
    public int available(@PathVariable String sku) { return inventoryService.available(sku); }
    @RequestMapping(value = "/{sku}", method = RequestMethod.PUT)
    public void correct(@PathVariable String sku, @RequestParam int count) { inventoryService.applyWarehouseCount(sku, count); }
}
