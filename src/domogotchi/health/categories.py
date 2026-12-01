"""Home health category names and defaults shared by config and scoring."""

HEALTH_CATEGORIES = (
    "air_quality",
    "thermal",
    "humidity",
    "security",
    "energy",
    "tasks",
    "devices",
)

DEFAULT_HEALTH_WEIGHTS = {
    "air_quality": 1.0,
    "thermal": 1.0,
    "humidity": 1.0,
    "security": 1.5,
    "energy": 0.5,
    "tasks": 0.5,
    "devices": 0.5,
}

DEFAULT_HEALTH_THRESHOLDS = {
    "air_quality": {
        "co2_good": 700.0,
        "co2_bad": 1500.0,
        "pm25_good": 10.0,
        "pm25_bad": 35.0,
    },
    "thermal": {
        "temp_min_good": 18.0,
        "temp_max_good": 24.0,
        "temp_min_bad": 10.0,
        "temp_max_bad": 32.0,
    },
    "humidity": {
        "humidity_min_good": 40.0,
        "humidity_max_good": 60.0,
        "humidity_min_bad": 20.0,
        "humidity_max_bad": 85.0,
    },
    "energy": {"power_good": 300.0, "power_bad": 3000.0},
    "security": {"critical_penalty": 100.0, "open_penalty": 25.0},
    "tasks": {"task_penalty": 50.0},
    "devices": {},
}
