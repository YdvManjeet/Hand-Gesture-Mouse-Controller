"""
Hand Gesture Mouse Controller
==============================

GESTURES:
  Right Hand:
  INDEX + THUMB pinched & held   → MOVE cursor
  INDEX + THUMB pinch x2 fast    → LEFT CLICK
  INDEX + THUMB pinch x3 fast    → DBL L-CLICK
  MIDDLE + THUMB pinch x2 fast   → RIGHT CLICK
  MIDDLE + THUMB pinch x3 fast   → DBL R-CLICK
  INDEX & MIDDLE UP (2-finger)   → SCROLL
  FIST                           → SHOW DESKTOP
  
  Left Hand:
  FIST + MOVE SIDEWAYS           → ALT+TAB (Task Switcher)

HOW CURSOR WORKS:
  - Cursor moves ONLY while index+thumb are pinched
  - The moment you release, cursor FREEZES at that exact spot
  - When you pinch again, cursor resumes from that frozen spot
  - No snapping, no resetting, no drifting

Run:
  py -3.11 gesture_mouse.py
"""

import cv2
import mediapipe as mp
import pyautogui
import numpy as np
import time
from collections import deque
import os
if os.name == 'nt':
    import ctypes
    # Force 1ms timer resolution so background waitKey() doesn't lag
    ctypes.windll.winmm.timeBeginPeriod(1)
    # Set High Priority class to prevent Efficiency Mode throttling
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00000080)

pyautogui.FAILSAFE = False
pyautogui.PAUSE    = 0

# ── MediaPipe setup ───────────────────────────────────────────────────────────
mp_hands = mp.solutions.hands
mp_draw  = mp.solutions.drawing_utils
mp_style = mp.solutions.drawing_styles
detector = mp_hands.Hands(
    static_image_mode=False,
    max_num_hands=2,
    min_detection_confidence=0.8,
    min_tracking_confidence=0.8,
)

# ── Screen / camera ───────────────────────────────────────────────────────────
SW, SH       = pyautogui.size()
CAM_W, CAM_H = 640, 480

# ── Pinch threshold (normalized 0‒1, not pixels) ─────────────────────────────
# Normalized means it doesn't matter how far your hand is from the camera
PINCH_ON  = 0.035   # closer than this = pinching (lowered so fingers must physically touch)
PINCH_OFF = 0.055   # farther than this = open  (hysteresis gap increased to prevent flickering)

# ── Cursor buffer ─────────────────────────────────────────────────────────────
# We smooth the INDEX FINGERTIP (not wrist) for precision
# but average over many frames to kill jitter
BUF_SIZE = 3
ix_buf   = deque(maxlen=BUF_SIZE)
iy_buf   = deque(maxlen=BUF_SIZE)

# The cursor's frozen position — updated ONLY inside MOVE gesture
frozen_x, frozen_y = pyautogui.position()

# Whether the cursor has been placed at least once
cursor_placed = False

# ── Minimum frames pinch must be held before cursor starts moving ─────────────
# This prevents a single-frame flicker from nudging the cursor
PINCH_CONFIRM = 6
it_hold_count = 0   # consecutive frames index+thumb has been pinched

# ── Multi-click tracker ──────────────────────────────────────────────────────
DOUBLE_GAP     = 0.60   # max seconds between tap1-release and tap2

class MultiTap:
    def __init__(self):
        self.held         = False
        self.last_release = 0.0
        self.tap_count    = 0
        self.last_fired   = 0.0

    def update(self, pinching, t):
        fired_single = False
        fired_double = False
        
        if pinching and not self.held:
            self.held = True
            gap = t - self.last_release
            if 0.05 < gap < DOUBLE_GAP:
                self.tap_count += 1
                if self.tap_count == 2:
                    fired_single = True
                elif self.tap_count == 3:
                    fired_double = True
                    self.tap_count = 0  # reset after double click
                    self.last_fired = t
            else:
                self.tap_count = 1
                
        elif not pinching and self.held:
            self.last_release = t
            self.held = False
            
        return fired_single, fired_double

lc_tap = MultiTap()   # index + thumb
rc_tap = MultiTap()   # middle + thumb

# ── Scroll ────────────────────────────────────────────────────────────────────
scroll_anchor = None     # normalized y when scroll gesture started
SCROLL_DEAD   = 0.018    # normalized dead zone  (~8px at 480p)
SCROLL_SCALE  = 2000     # multiply delta by this to get scroll ticks (increased for Windows wheel delta)

# ── Helpers ───────────────────────────────────────────────────────────────────

def ndist(a, b):
    """Euclidean distance in normalized landmark space."""
    return ((a.x - b.x)**2 + (a.y - b.y)**2) ** 0.5

def tip(lms, i):
    return lms[i]

# map_cursor removed in favor of relative movement logic

# ── Colours ───────────────────────────────────────────────────────────────────
C = {
    "IDLE":    (140, 140, 140),
    "MOVE":    ( 30, 220,  90),
    "LCLICK":  ( 50, 140, 255),
    "RCLICK":  (210,  50, 255),
    "SCROLL":  (255, 200,  30),
    "FIST":    ( 30,  30, 255),
    "L-FIST":  ( 50, 255, 255),
}

# ── HUD ───────────────────────────────────────────────────────────────────────
def hud(frame, state, it_d, mt_d, im_d):
    h, w = frame.shape[:2]
    ov   = frame.copy()
    cv2.rectangle(ov, (0,0), (w,145), (6,8,14), -1)
    cv2.addWeighted(ov, 0.55, frame, 0.45, 0, frame)

    col = C.get(state, C["IDLE"])
    cv2.putText(frame, state, (14, 38),
                cv2.FONT_HERSHEY_DUPLEX, 1.0, col, 2)

    # Gesture legend bottom-right
    legend = [
        "R: I+T hold  = MOVE",
        "R: I+T x2    = L-CLICK",
        "R: I+T x3    = DBL L-CLICK",
        "R: M+T x2    = R-CLICK",
        "R: M+T x3    = DBL R-CLICK",
        "R: I+M UP    = SCROLL",
        "R: Fist      = Desktop",
        "L: Fist+Move = Alt+Tab"
    ]
    for i, txt in enumerate(legend):
        cv2.putText(frame, txt, (w-225, h-122+i*15),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.33, (150,150,150), 1)

    # Pinch distance bars (normalized → bar width)
    bars = [
        ("I+T", it_d, C["LCLICK"]),
        ("M+T", mt_d, C["RCLICK"])
    ]
    for i, (lbl, d, col) in enumerate(bars):
        bx, by = 12 + i*200, 98
        bw = min(int(d / 0.20 * 180), 180)
        active = d < PINCH_ON
        cv2.rectangle(frame, (bx,by), (bx+180,by+16), (35,35,45), -1)
        cv2.rectangle(frame, (bx,by), (bx+bw, by+16),
                      col if active else (60,60,70), -1)
        cv2.putText(frame, lbl, (bx, by-3),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.33, (180,180,180), 1)

    cv2.putText(frame, "Q=quit", (w-60, h-6),
                cv2.FONT_HERSHEY_SIMPLEX, 0.36, (90,90,90), 1)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    global frozen_x, frozen_y, cursor_placed
    global it_hold_count, scroll_anchor

    move_anchor = None
    cursor_anchor = None

    cap = cv2.VideoCapture(0)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  CAM_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_H)
    cap.set(cv2.CAP_PROP_FPS, 30)

    print("="*52)
    print("  Right: Index+Thumb HOLD     → Move cursor")
    print("  Right: Index+Thumb x2 fast  → Left click")
    print("  Right: Index+Thumb x3 fast  → Double L-click")
    print("  Right: Middle+Thumb x2 fast → Right click")
    print("  Right: Middle+Thumb x3 fast → Double R-click")
    print("  Right: Index+Middle UP      → Scroll up/down")
    print("  Right: Fist                 → Desktop")
    print("  Left:  Fist + Move sideways → Alt+Tab")
    print("  Q to quit")
    print("="*52)

    # Create a resizable window that maintains aspect ratio
    cv2.namedWindow("Gesture Mouse", cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)

    # Track pinch state with hysteresis
    it_pinching = False   # True = currently in pinch (with hysteresis)
    mt_pinching = False
    im_pinching = False

    desktop_shown = False
    last_fist_time = 0.0
    last_open_time = 0.0
    
    right_fist_closed = False
    left_fist_closed = False
    left_fist_x = 0.0

    state = "IDLE"

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame  = cv2.flip(frame, 1)
        fh, fw = frame.shape[:2]
        result = detector.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

        state  = "IDLE"
        it_d   = 0.15
        mt_d   = 0.15
        im_d   = 0.15
        
        right_hand_found = False
        left_hand_found = False

        if result.multi_hand_landmarks:
            for hand_idx, hl in enumerate(result.multi_hand_landmarks):
                label = result.multi_handedness[hand_idx].classification[0].label
                lms = hl.landmark
                now = time.time()
                
                mp_draw.draw_landmarks(
                    frame, hl, mp_hands.HAND_CONNECTIONS,
                    mp_style.get_default_hand_landmarks_style(),
                    mp_style.get_default_hand_connections_style())

                # Fist / Open Hand detection
                # Check if all four fingers' tips are closer to wrist than their PIP joints
                fingers_curled = [
                    ndist(lms[0], lms[8])  < ndist(lms[0], lms[6]),
                    ndist(lms[0], lms[12]) < ndist(lms[0], lms[10]),
                    ndist(lms[0], lms[16]) < ndist(lms[0], lms[14]),
                    ndist(lms[0], lms[20]) < ndist(lms[0], lms[18])
                ]
                is_fist = all(fingers_curled)
                is_open = not any(fingers_curled)

                if label == "Right":
                    right_hand_found = True
                    # Raw distances in normalized space
                    it_d = ndist(lms[8],  lms[4])    # index tip ↔ thumb tip
                    mt_d = ndist(lms[12], lms[4])    # middle tip ↔ thumb tip
                    im_d = ndist(lms[8],  lms[12])   # index tip ↔ middle tip

                    # ── Hysteresis: update pinch booleans ────────────────────────
                    if it_d < PINCH_ON:
                        it_pinching = True
                    elif it_d > PINCH_OFF:
                        it_pinching = False

                    if mt_d < PINCH_ON:
                        mt_pinching = True
                    elif mt_d > PINCH_OFF:
                        mt_pinching = False

                    if im_d < PINCH_ON:
                        im_pinching = True
                    elif im_d > PINCH_OFF:
                        im_pinching = False

                    if is_fist:
                        state = "FIST"
                        if not right_fist_closed:
                            right_fist_closed = True
                            pyautogui.hotkey('win', 'd')
                    else:
                        right_fist_closed = False

                    # Evaluate states exclusively
                    is_lclick_move = it_pinching and not mt_pinching and not is_fist
                    is_rclick = mt_pinching and not it_pinching and not is_fist
                    
                    # Scroll: Index and Middle are NOT curled, Ring and Pinky ARE curled (like a peace sign / 2 fingers pointing up)
                    is_scroll = (not fingers_curled[0]) and (not fingers_curled[1]) and fingers_curled[2] and fingers_curled[3] and not it_pinching and not mt_pinching

                    # ── SCROLL — index + middle pointing up ──────────────────────────
                    if is_scroll:
                        state         = "SCROLL"
                        it_hold_count = 0
                        ix_buf.clear()
                        iy_buf.clear()
                        move_anchor = None

                        # Use midpoint of index+middle as scroll handle
                        ref_y = (lms[8].y + lms[12].y) / 2.0

                        if scroll_anchor is None:
                            scroll_anchor = ref_y
                        else:
                            delta = ref_y - scroll_anchor    # hand moves up -> ref_y decreases -> delta is negative -> scrolls down
                            if abs(delta) > SCROLL_DEAD:
                                ticks = int(delta * SCROLL_SCALE)
                                if ticks != 0:
                                    pyautogui.scroll(ticks)
                                    scroll_anchor += ticks / SCROLL_SCALE         # sliding anchor smoothly

                        # Visual
                        mx = int((lms[8].x + lms[12].x) / 2 * fw)
                        my = int((lms[8].y + lms[12].y) / 2 * fh)
                        cv2.circle(frame, (mx, my), 12, C["SCROLL"], -1)

                    else:
                        scroll_anchor = None

                    # ── MOVE — index + thumb pinched ──────────────────────────────
                    if is_lclick_move:
                        it_hold_count += 1

                        if it_hold_count >= PINCH_CONFIRM:
                            state = "MOVE"

                            # Use index fingertip in normalized space
                            nx = lms[8].x
                            ny = lms[8].y

                            ix_buf.append(nx)
                            iy_buf.append(ny)

                            # Need at least half the buffer before we trust position
                            if len(ix_buf) >= BUF_SIZE // 2:
                                curr_nx = float(np.mean(ix_buf))
                                curr_ny = float(np.mean(iy_buf))

                                if move_anchor is None:
                                    move_anchor = (curr_nx, curr_ny)
                                    cursor_anchor = (frozen_x, frozen_y)
                                else:
                                    dx = curr_nx - move_anchor[0]
                                    dy = curr_ny - move_anchor[1]
                                    
                                    MARGIN = 0.22
                                    span = 1.0 - 2.0 * MARGIN
                                    
                                    sx = cursor_anchor[0] + (dx / span) * SW
                                    sy = cursor_anchor[1] + (dy / span) * SH

                                    # Clamp target to screen bounds
                                    target_x = max(0, min(sx, SW - 1))
                                    target_y = max(0, min(sy, SH - 1))

                                    # ── KEY FIX: Exponential Moving Average (EMA) for smoothness ─
                                    SMOOTH_FACTOR = 0.65
                                    frozen_x += (target_x - frozen_x) * SMOOTH_FACTOR
                                    frozen_y += (target_y - frozen_y) * SMOOTH_FACTOR

                                    pyautogui.moveTo(int(frozen_x), int(frozen_y))
                                    cursor_placed = True

                        # Visual dot on pinch point
                        px = int((lms[8].x + lms[4].x) / 2 * fw)
                        py = int((lms[8].y + lms[4].y) / 2 * fh)
                        cv2.circle(frame, (px, py), 11, C["MOVE"], -1)

                    else:
                        # ── RELEASED — clear buffer, hold count ──────────────
                        it_hold_count = 0
                        ix_buf.clear()
                        iy_buf.clear()
                        move_anchor = None

                    # ── CLICKS ───────────────────────────────────────────────
                    fired_l_single, fired_l_double = lc_tap.update(is_lclick_move, now)
                    fired_r_single, fired_r_double = rc_tap.update(is_rclick, now)

                    if fired_l_double:
                        state = "DBL LCLICK"
                        pyautogui.doubleClick()
                        px = int((lms[8].x + lms[4].x) / 2 * fw)
                        py = int((lms[8].y + lms[4].y) / 2 * fh)
                        cv2.circle(frame, (px, py), 32, C["LCLICK"], 4)
                        cv2.putText(frame, "DOUBLE L-CLICK",
                                    (px - 75, py - 32),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, C["LCLICK"], 2)

                    elif fired_l_single:
                        state = "LCLICK"
                        pyautogui.click()
                        px = int((lms[8].x + lms[4].x) / 2 * fw)
                        py = int((lms[8].y + lms[4].y) / 2 * fh)
                        cv2.circle(frame, (px, py), 28, C["LCLICK"], 3)
                        cv2.putText(frame, "LEFT CLICK",
                                    (px - 55, py - 32),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, C["LCLICK"], 2)

                    elif fired_r_double:
                        state = "DBL RCLICK"
                        pyautogui.doubleClick(button='right')
                        px = int((lms[12].x + lms[4].x) / 2 * fw)
                        py = int((lms[12].y + lms[4].y) / 2 * fh)
                        cv2.circle(frame, (px, py), 32, C["RCLICK"], 4)
                        cv2.putText(frame, "DOUBLE R-CLICK",
                                    (px - 75, py - 32),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, C["RCLICK"], 2)

                    elif fired_r_single:
                        state = "RCLICK"
                        pyautogui.rightClick()
                        px = int((lms[12].x + lms[4].x) / 2 * fw)
                        py = int((lms[12].y + lms[4].y) / 2 * fh)
                        cv2.circle(frame, (px, py), 28, C["RCLICK"], 3)
                        cv2.putText(frame, "RIGHT CLICK",
                                    (px - 60, py - 32),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, C["RCLICK"], 2)

                elif label == "Left":
                    left_hand_found = True
                    curr_x = lms[0].x  # Use wrist position for tab scrolling
                    
                    if is_fist:
                        state = "L-FIST"
                        if not left_fist_closed:
                            left_fist_closed = True
                            pyautogui.keyDown('alt')
                            pyautogui.press('tab')
                            left_fist_x = curr_x
                        else:
                            # If hand moves sideways by THRESHOLD, press tab or shift+tab
                            delta_x = curr_x - left_fist_x
                            TAB_THRESHOLD = 0.08
                            if delta_x > TAB_THRESHOLD:
                                pyautogui.press('tab')
                                left_fist_x += TAB_THRESHOLD
                            elif delta_x < -TAB_THRESHOLD:
                                pyautogui.keyDown('shift')
                                pyautogui.press('tab')
                                pyautogui.keyUp('shift')
                                left_fist_x -= TAB_THRESHOLD
                    else:
                        if left_fist_closed:
                            left_fist_closed = False
                            pyautogui.keyUp('alt')

        if not right_hand_found:
            # ── NO RIGHT HAND DETECTED ─────────────────────────────────────────
            right_fist_closed = False
            it_hold_count = 0
            it_pinching   = False
            mt_pinching   = False
            im_pinching   = False
            ix_buf.clear()
            iy_buf.clear()
            scroll_anchor = None
            move_anchor = None
            last_fist_time = 0.0
            last_open_time = 0.0

        if not left_hand_found:
            # ── NO LEFT HAND DETECTED ──────────────────────────────────────────
            if left_fist_closed:
                left_fist_closed = False
                pyautogui.keyUp('alt')

        hud(frame, state, it_d, mt_d, im_d)
        cv2.imshow("Gesture Mouse", frame)

        if cv2.waitKey(1) & 0xFF in (ord('q'), 27):
            break

    cap.release()
    cv2.destroyAllWindows()
    detector.close()
    
    # Ensure ALT is released if we exit
    if left_fist_closed:
        pyautogui.keyUp('alt')
        
    if os.name == 'nt':
        ctypes.windll.winmm.timeEndPeriod(1)

if __name__ == "__main__":
    main()
