from collections import deque
import cv2

from navigations.navigation import Navigation
from camera.camera import Camera
from motors.motor import DualMotorController


# =========================
# CONFIG
# =========================
SPEED = 0.3
TURN_ANGLE = 90
TOLERANCE = 5  # degrees
HEADING_KP = 0.01
MAX_HEADING_ADJUST = 0.2  # max speed delta for heading correction


# =========================
# STATE MAP
# =========================
ID_TO_STATE = {
    0: "stop",
    1: "forward",
    2: "left",
    3: "right",
    4: "reverse"
}


# =========================
# HELPERS
# =========================
def angle_diff(target, current):
    return (target - current + 180) % 360 - 180


# Optional smoothing (recommended)
heading_buffer = deque(maxlen=5)

def get_filtered_heading(nav):
    h = nav.get_heading()
    if h is None:
        return sum(heading_buffer) / len(heading_buffer) if heading_buffer else None
    heading_buffer.append(h)
    return sum(heading_buffer) / len(heading_buffer)


def heading_correction(target, current):
    error = angle_diff(target, current)
    return max(-MAX_HEADING_ADJUST, min(MAX_HEADING_ADJUST, HEADING_KP * error))


def drive_straight(motor, target_heading, speed, reverse=False):
    if target_heading is None:
        return

    current = get_filtered_heading(nav)
    if current is None:
        return

    correction = heading_correction(target_heading, current)

    if reverse:
        left_speed = max(0, speed - correction)
        right_speed = max(0, speed + correction)
        motor.set_left(left_speed, 1)
        motor.set_right(right_speed, 1)
    else:
        left_speed = max(0, speed + correction)
        right_speed = max(0, speed - correction)
        motor.set_left(left_speed, 0)
        motor.set_right(right_speed, 0)


# =========================
# INIT
# =========================
nav = Navigation()
cam = Camera()
motor = DualMotorController()

aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
aruco_params = cv2.aruco.DetectorParameters()
detector = cv2.aruco.ArucoDetector(aruco_dict, aruco_params)

movement_state = "forward"
last_state = None
heading_target = None
last_ids = None  # Track last detected IDs to avoid redundant drawing


# =========================
# MAIN LOOP
# =========================
try:
    while True:

        frame = cam.read()

        if frame is None or frame.size == 0:
            continue

        # Fix alpha channel if present
        if len(frame.shape) == 3 and frame.shape[2] == 4:
            frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

        if len(frame.shape) != 3 or frame.shape[2] not in (1, 3):
            continue

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        corners, ids, _ = detector.detectMarkers(gray)

        if ids is not None:
            detected = set(ids.flatten())

            for marker_id in detected:
                if marker_id in ID_TO_STATE:
                    movement_state = ID_TO_STATE[marker_id]
                    break

            # Only draw markers when IDs change (avoid redundant drawing)
            ids_tuple = tuple(sorted(ids.flatten())) if ids is not None else None
            if ids_tuple != last_ids:
                cv2.aruco.drawDetectedMarkers(frame, corners, ids)
                last_ids = ids_tuple

        # =========================
        # APPLY MOVEMENT
        # =========================
        if movement_state != last_state:

            print("STATE:", movement_state)

            match movement_state:

                case "stop":
                    motor.stop()

                case "forward":
                    heading_target = get_filtered_heading(nav)
                    print(f"START FORWARD HEADING: {heading_target:.2f}")
                    motor.forward(SPEED)

                case "reverse":
                    heading_target = get_filtered_heading(nav)
                    print(f"START REVERSE HEADING: {heading_target:.2f}")
                    motor.reverse(SPEED)

                case "left":
                    print("TURNING LEFT")

                    start = get_filtered_heading(nav)
                    target = (start - TURN_ANGLE) % 360

                    while True:
                        current = get_filtered_heading(nav)
                        diff = angle_diff(target, current)

                        print(f"Target: {target:.2f}, Current: {current:.2f}, Diff: {diff:.2f}")

                        if abs(diff) < TOLERANCE:
                            break

                        motor.turn_left(SPEED)

                    motor.stop()
                    print("TURN LEFT DONE")
                    heading_target = get_filtered_heading(nav)
                    movement_state = "forward"


                case "right":
                    print("TURNING RIGHT")

                    start = get_filtered_heading(nav)
                    target = (start + TURN_ANGLE) % 360

                    while True:
                        current = get_filtered_heading(nav)
                        diff = angle_diff(target, current)

                        print(f"Target: {target:.2f}, Current: {current:.2f}, Diff: {diff:.2f}")

                        if abs(diff) < TOLERANCE:
                            break

                        motor.turn_right(SPEED)

                    motor.stop()
                    print("TURN RIGHT DONE")
                    heading_target = get_filtered_heading(nav)
                    movement_state = "forward"

            last_state = movement_state

        if movement_state == "forward":
            drive_straight(motor, heading_target, SPEED)
        elif movement_state == "reverse":
            drive_straight(motor, heading_target, SPEED, reverse=True)

        # =========================
        # DISPLAY (downscale for performance)
        # =========================
        # Resize to 320x240 for display only (processing stays at 640x480)
        display_frame = cv2.resize(frame, (320, 240))
        cv2.imshow("RiceRaker Feed", display_frame)

        key = cv2.waitKey(1) & 0xFF

        if key == ord('q') or key == 27:
            break
        elif key == ord('s'):
            motor.stop()

except KeyboardInterrupt:
    pass

finally:
    motor.stop()
    cv2.destroyAllWindows()