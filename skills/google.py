import webbrowser
from voice import speak

def google_search(query):
    speak("Searching Google")
    webbrowser.open(f"https://www.google.com/search?q={query}")