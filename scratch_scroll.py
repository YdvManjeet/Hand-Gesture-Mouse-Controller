import pyautogui
import time

print("Waiting 3 seconds... switch to a scrollable window (like a browser or code editor).")
time.sleep(3)
print("Scrolling 1...")
pyautogui.scroll(1)
time.sleep(1)
print("Scrolling 120...")
pyautogui.scroll(120)
time.sleep(1)
print("Scrolling -120...")
pyautogui.scroll(-120)
