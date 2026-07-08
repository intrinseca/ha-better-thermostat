import json
import os

config_dir = "/config"
storage_dir = os.path.join(config_dir, ".storage")

# 1. Add "Living Room" to core.area_registry
area_path = os.path.join(storage_dir, "core.area_registry")
if os.path.exists(area_path):
    with open(area_path, "r") as f:
        area_data = json.load(f)
else:
    area_data = {"version": 1, "minor_version": 0, "key": "core.area_registry", "data": {"areas": []}}

areas = area_data["data"]["areas"]
if not any(a["id"] == "living_room" for a in areas):
    areas.append({
        "id": "living_room",
        "name": "Living Room",
        "picture": None,
        "aliases": [],
        "created_at": "2026-07-07T00:00:00.000000+00:00",
        "modified_at": "2026-07-07T00:00:00.000000+00:00"
      })
    with open(area_path, "w") as f:
        json.dump(area_data, f, indent=2)
    print("Registered Living Room area in core.area_registry.")

# 2. Assign mock entities to the "Living Room" area in core.entity_registry
entity_path = os.path.join(storage_dir, "core.entity_registry")
if os.path.exists(entity_path):
    with open(entity_path, "r") as f:
        entity_data = json.load(f)
    
    entities = entity_data["data"]["entities"]
    mock_entity_ids = {
        "sensor.living_room_temperature",
        "climate.living_room_heater",
        "climate.living_room_ac",
        "binary_sensor.living_room_window",
        "switch.living_room_window",
        "number.living_room_temperature_slider"
    }

    modified_count = 0
    for entity in entities:
        if entity["entity_id"] in mock_entity_ids:
            entity["area_id"] = "living_room"
            modified_count += 1

    with open(entity_path, "w") as f:
        json.dump(entity_data, f, indent=2)
    print(f"Assigned {modified_count} mock entities to Living Room area successfully.")
else:
    print("Warning: core.entity_registry not found. Could not assign entities to area.")
