# Gesture Mouse Controller: Detailed Project Report

## 1. Project Overview
The **Gesture Mouse Controller** is an advanced, touchless human-computer interaction (HCI) software application. It utilizes a standard webcam to track hand movements in real-time, mapping physical gestures to system-level mouse and keyboard actions. The project replaces the need for a physical mouse, enabling users to move the cursor, click, scroll, and manage their desktop workspace using intuitive hand gestures.

## 2. Core Features & Gestures
The application supports a robust suite of gestures, designed to feel natural while preventing accidental inputs (collisions):

| Action | Physical Gesture | Mechanism |
| :--- | :--- | :--- |
| **Move Cursor** | Pinch Index & Thumb and Hold | The cursor "attaches" to the hand's movement. Releasing the pinch instantly freezes the cursor in place (zero drift). |
| **Left Click** | Tap Index & Thumb 2x Fast | Executes a standard left-click. |
| **Double Left Click**| Tap Index & Thumb 3x Fast | Executes a double left-click immediately following a single left-click. |
| **Right Click** | Tap Middle & Thumb 2x Fast | Executes a standard right-click context menu action. |
| **Double Right Click**| Tap Middle & Thumb 3x Fast | Executes a double right-click. |
| **Scroll Up/Down** | Index & Middle Extended UP | Mimics a two-finger trackpad drag. Ring and pinky must be curled. Moving the hand up/down scrolls the active window. |
| **Show/Hide Desktop**| Rapid FIST ↔ OPEN transition | Quickly closing all fingers to a fist minimizes all tabs (`Win + D`). Rapidly opening the fist restores them. |

## 3. Technical Architecture & Dependencies
The project is built entirely in Python and relies on four major libraries:
- **MediaPipe (`mp.solutions.hands`)**: Powered by Google, this neural network framework provides ultra-fast, high-precision detection of 21 3D hand landmarks.
- **OpenCV (`cv2`)**: Handles webcam video capture, frame flipping, and drawing the on-screen Heads-Up Display (HUD) overlay.
- **PyAutoGUI**: Executes the system-level OS commands for moving the cursor, clicking, scrolling, and firing keyboard shortcuts.
- **Windows API (`ctypes`)**: Modifies Windows-specific process execution states to prevent background throttling.

## 4. Key Algorithms & Optimizations

### 4.1. Relative Cursor Movement & Freezing
Traditional gesture mice map the camera frame to the monitor screen (e.g., top-left of camera = top-left of monitor). This forces users to hold their arm uncomfortably high. 
**Optimization:** This project uses *Relative Movement*. The cursor only moves when the hand is actively pinched. When released, the cursor's coordinate freezes. When the user pinches again, it resumes from the frozen coordinate, allowing users to keep their hand in a comfortable, relaxed position.

### 4.2. Exponential Moving Average (EMA) Smoothing
Raw hand tracking data contains microscopic jitter that makes precise clicking impossible. 
**Optimization:** An EMA algorithm (`frozen_x += (target_x - frozen_x) * SMOOTH_FACTOR`) was implemented alongside a 3-frame rolling buffer. This provides a buttery-smooth cursor glide while maintaining highly responsive, snappy tracking speed.

### 4.3. Multi-Tap Class (Asynchronous Click Tracking)
Differentiating between a single click, a double click, and a click-and-drag is computationally difficult.
**Optimization:** A custom `MultiTap` tracker measures the precise time delta (`gap`) between pinch releases. If the gap is under `0.60` seconds, it increments a tap counter. 2 taps trigger a single click, and 3 taps instantly trigger a double click, perfectly mimicking the behavior of a mechanical mouse switch.

### 4.4. Gesture Collision Avoidance
Early versions of the software struggled with overlapping gestures (e.g., scrolling accidentally triggering the "Open Hand" desktop gesture).
**Optimization:** The scrolling gesture was rewritten to require the Index and Middle fingers to be completely extended, while the Ring and Pinky fingers are completely curled. This mathematically guarantees the hand is neither "Open" nor a "Fist", ensuring zero collision between states. Furthermore, the Desktop gesture requires a strict transition time limit (`< 0.8s`), ignoring hands that enter the frame already opened or closed.

### 4.5. Background Execution Anti-Throttling
By default, Windows 10/11 places minimized camera applications into "Efficiency Mode", drastically dropping the timer resolution from 1ms to 16ms, causing massive lag in OpenCV's message pump.
**Optimization:** The script invokes native `ctypes` to elevate the process priority to `0x00000080` (High Priority) and forces a global Windows timer resolution of 1ms (`timeBeginPeriod(1)`). This allows the gesture mouse to run flawlessly in the background, even when fully minimized.

## 5. Potential Future Improvements
- **Multi-Monitor Support:** Extending the relative bounding box to account for dual-monitor setups.
- **Dynamic Sensitivity:** Adding a settings file (`config.json`) to allow users to tweak the `SMOOTH_FACTOR` and `SCROLL_SCALE` without editing the Python code.
- **Volume Control:** Utilizing the distance between the thumb and index finger (while holding a specific modifier gesture) to control system volume.
