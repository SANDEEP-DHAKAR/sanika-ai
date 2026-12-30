import os
from voice import speak

def open_chrome():
    speak("Opening Chrome")
    os.system("start chrome")

def open_code():
    speak("Opening Visual Studio Code")
    os.system("code")