from listener import listen
from voice import speak
from brain import process_command
from config import WAKE_WORD

speak("Jarvis activated")

while True:

    text = listen()

    if WAKE_WORD in text:

        speak("Yes bhai")

        command = listen()

        if "exit" in command or "stop" in command:
            speak("Shutting down")
            break

        process_command(command)