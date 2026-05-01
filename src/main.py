from collections import deque
import cv2
import multiprocessing as mp
import queue
import time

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


def drive_straight(motor, nav, target_heading, speed, reverse=False):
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


def camera_worker(state_queue, stop_event):
    cam = Camera()
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    aruco_params = cv2.aruco.DetectorParameters()
    detector = cv2.aruco.ArucoDetector(aruco_dict, aruco_params)

    last_ids = None

    try:
        while not stop_event.is_set():
            frame = cam.read()
            if frame is None or getattr(frame, "size", 0) == 0:
                continue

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
                        try:
                            state_queue.put_nowait(ID_TO_STATE[marker_id])
                        except queue.Full:
                            pass
                        break

                ids_tuple = tuple(sorted(ids.flatten()))
                if ids_tuple != last_ids:
                    cv2.aruco.drawDetectedMarkers(frame, corners, ids)
                    last_ids = ids_tuple

            display_frame = cv2.resize(frame, (320, 240))
            cv2.imshow("RiceRaker Feed", display_frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q") or key == 27:
                stop_event.set()
                try:
                    state_queue.put_nowait("stop")
                except queue.Full:
                    pass
                break
            elif key == ord("s"):
                try:
                    state_queue.put_nowait("stop")
                except queue.Full:
                    pass
    finally:
        cam.release()
        cv2.destroyAllWindows()


def get_next_state(state_queue):
    try:
        return state_queue.get_nowait()
    except queue.Empty:
        return None


def main():
    nav = Navigation()
    motor = DualMotorController()

    movement_state = "forward"
    last_state = None
    heading_target = None

    state_queue = mp.Queue(maxsize=4)
    stop_event = mp.Event()
    camera_proc = mp.Process(target=camera_worker, args=(state_queue, stop_event), daemon=True)
    camera_proc.start()

    try:
        while not stop_event.is_set():
            new_state = get_next_state(state_queue)
            if new_state is not None:
                movement_state = new_state

            if movement_state != last_state:
                print("STATE:", movement_state)

                match movement_state:
                    case "stop":
                        motor.stop()
                    case "forward":
                        heading_target = get_filtered_heading(nav)
                        if heading_target is None:
                            print("START FORWARD HEADING: unavailable")
                        else:
                            print(f"START FORWARD HEADING: {heading_target:.2f}")
                        motor.forward(SPEED)
                    case "reverse":
                        heading_target = get_filtered_heading(nav)
                        if heading_target is None:
                            print("START REVERSE HEADING: unavailable")
                        else:
                            print(f"START REVERSE HEADING: {heading_target:.2f}")
                        motor.reverse(SPEED)
                    case "left":
                        print("TURNING LEFT")
                        start = get_filtered_heading(nav)
                        target = (start - TURN_ANGLE) % 360

                        while not stop_event.is_set():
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

                        while not stop_event.is_set():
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
                drive_straight(motor, nav, heading_target, SPEED)
            elif movement_state == "reverse":
                drive_straight(motor, nav, heading_target, SPEED, reverse=True)

            time.sleep(0.01)
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        motor.stop()
        stop_event.set()
        camera_proc.join(timeout=2)


if __name__ == "__main__":
    if mp.get_start_method(allow_none=True) != "spawn":
        mp.set_start_method("spawn")
    main()


