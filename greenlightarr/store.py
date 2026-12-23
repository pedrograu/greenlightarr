"""What the bot remembers between restarts."""

import json
import os


class Store:
    def __init__(self, path):
        self.path = path
        try:
            with open(path) as file:
                self.data = json.load(file)
        except FileNotFoundError:
            self.data = {"offset": 0, "baseline": False, "requests": {}}

    def save(self):
        temporary = self.path + ".new"
        with open(temporary, "w") as file:
            json.dump(self.data, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, self.path)
