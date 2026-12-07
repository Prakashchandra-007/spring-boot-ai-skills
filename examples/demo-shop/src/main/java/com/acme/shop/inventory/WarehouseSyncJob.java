package com.acme.shop.inventory;
@Component
@RequiredArgsConstructor
public class WarehouseSyncJob {
    private final WarehouseClient warehouseClient;
    private final InventoryService inventoryService;
    @Scheduled(cron = "0 0 * * * *")
    public void sync() {
        for (WarehouseStock w : warehouseClient.allStock()) {
            inventoryService.applyWarehouseCount(w.getSku(), w.getCount());
        }
    }
}
