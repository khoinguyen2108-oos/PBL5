"""Patch main.py: add capacity check in entry path."""
with open('main.py', encoding='utf-8') as f:
    content = f.read()

# Find the entry section and add capacity check
old = '''    if inside_record is None:
        record_id = db.vehicle_entry(plate, vehicle_type, img_b64)'''

new = '''    if inside_record is None:
        # Kiem tra gioi han cho (5 xe may + 5 o to)
        CAPACITY = {"motorbike": 5, "car": 5}
        current = db.count_inside_by_type(vehicle_type)
        cap_limit = CAPACITY.get(vehicle_type, 5)
        if current >= cap_limit:
            type_label = "xe may" if vehicle_type == "motorbike" else "o to"
            return JSONResponse({
                "success": False,
                "action":  None,
                "plate":   plate,
                "message": f"Bai da day cho {type_label}! ({current}/{cap_limit} cho). Vui long cho xe ra truoc.",
            })

        record_id = db.vehicle_entry(plate, vehicle_type, img_b64)'''

if old in content:
    content = content.replace(old, new, 1)
    print("Capacity check added OK")
else:
    print("ERROR: target not found!")
    # Show what's around that area
    idx = content.find('if inside_record is None:')
    print(repr(content[idx:idx+200]))

with open('main.py', 'w', encoding='utf-8') as f:
    f.write(content)
print("Done.")
