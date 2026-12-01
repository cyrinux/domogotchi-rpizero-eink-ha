# Home health score

The optional home health score turns selected home data into a playful 0–100
number. It is **not** a medical, safety or security assessment. Use certified
alarms and sensors for real protection.

Enable/disable and tune it in configuration:

```yaml
health:
  enabled: true
  min_categories: 2
  disabled: []
  weights:
    air_quality: 1.0
    thermal: 1.0
    humidity: 1.0
    security: 1.5
    energy: 0.5
    tasks: 0.5
    devices: 0.5
  thresholds:
    air_quality: {co2_good: 700, co2_bad: 1500, pm25_good: 10, pm25_bad: 35}
    thermal: {temp_min_good: 18, temp_max_good: 24, temp_min_bad: 10, temp_max_bad: 32}
    humidity: {humidity_min_good: 40, humidity_max_good: 60, humidity_min_bad: 20, humidity_max_bad: 85}
    energy: {power_good: 300, power_bad: 3000}
    security: {critical_penalty: 100, open_penalty: 25}
    tasks: {task_penalty: 50}
```

## Categories

| Category | Inputs | Scoring |
| --- | --- | --- |
| Air quality | `co2`, `pm25` | 100 at/below the good threshold, linearly down to 0 at/below the bad threshold; takes the worse of available readings |
| Thermal comfort | `temperature` | 100 inside the good range, linearly declining toward the bad range |
| Humidity | `humidity` | 100 inside 40–60% by default, declining outside |
| Security | `smoke`, `water_leak`, `window_open`, `door_open` | 100 clear; 0 on smoke/leak critical; opening penalties for windows/doors |
| Energy | `power` or `energy` | 100 at/below `power_good`, 0 at/above `power_bad` |
| Household tasks | `tasks` map | Penalty for `overdue`, `pending`, `dirty`, `due`, `late`, `running` |
| Device availability | `devices` map, or sensor availability | Percentage available |

## Missing data

Missing is not healthy:

- A category with no usable input gets `score: null`, is listed in `missing`,
  and is excluded from the weighted average.
- If fewer than `min_categories` categories are available, the overall score is
  `null` and `status` is `insufficient_data`.
- A sensor in state `unavailable`/`unknown`/`missing` contributes no score.
- The Home Assistant sensor receives `null` for insufficient data; Home Assistant
  shows it as unknown/unavailable rather than 100.

The category details are included in the state payload under
`health.categories` so dashboards can explain why a score dropped.

## Overall score

Available categories are combined by weight:

```
score = sum(category_score * weight) / sum(weight)
```

rounded to an integer for display and state. Disabling a category or setting its
weight to zero removes it. Weights and thresholds are configuration; no Python
formulas are user-editable.

## Display

- Pet/dashboard footer shows the score as a heart icon plus a number.
- Dashboard has a "HEALTH" row.
- When insufficient, the display shows `--` rather than a misleading score, and
  the HA sensor is unknown.

## Limitations

- It is intentionally simple and not a scientific index.
- It trusts the sensors and the structured home state supplied over MQTT.
- A missing sensor is not a guarantee that the house is unhealthy, only that the
  score cannot make a claim.
- Do not use it to decide whether to ignore a smoke or leak alarm.
