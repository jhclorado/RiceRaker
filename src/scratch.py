from pymavlink import mavutil

master = mavutil.mavlink_connection('/dev/ttyACM0', baud=57600)

master.wait_heartbeat()
print("connected to pixhawk")

while True:
    msg = master.recv_match(type='VFR_HUD', blocking=True)
    if msg:
        heading = msg.heading
        print(f"Heading: {heading}")

        
