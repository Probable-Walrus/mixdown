import json
import sys
import tkinter
from tkinter import filedialog


def main():
    window = tkinter.Tk()
    window.withdraw()
    window.attributes("-topmost", True)
    window.update()
    start = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None
    folder = filedialog.askdirectory(parent=window, initialdir=start, title="Choose a folder", mustexist=True)
    print(json.dumps({"path": folder or ""}))


if __name__ == "__main__":
    main()
