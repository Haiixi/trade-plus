package com.tradepulse.zone.api;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.zone.dto.response.ZoneViews;
import com.tradepulse.zone.service.ZoneService;

import lombok.RequiredArgsConstructor;

/** 区域查询 API（B10）：GET 列表 / 详情；前端图表优先读取该数据源（B36）。 */
@RestController
@RequestMapping("/api/v1/zones")
@RequiredArgsConstructor
public class ZoneController {

    private final ZoneService zoneService;

    @GetMapping
    public ResponseEntity<ZoneViews.ZoneList> list(
            @RequestParam(required = false) String instrumentId,
            @RequestParam(required = false) String interval,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) String direction,
            @RequestParam(required = false) String zoneType,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "100") int size) {
        return ResponseEntity.ok(
                zoneService.list(instrumentId, interval, status, direction, zoneType, page, size));
    }

    @GetMapping("/{publicId}")
    public ResponseEntity<ZoneViews.Zone> get(@PathVariable String publicId) {
        return ResponseEntity.ok(zoneService.get(publicId));
    }
}
