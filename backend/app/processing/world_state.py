from datetime import datetime

class WorldStateManager:
    def __init__(self):
        self.state = {
            "timestamp": datetime.now().isoformat(),
            "active_application": None,
            "active_window_title": None,
            "current_project": None,
            "recent_ocr": [],
            "current_task_candidates": []
        }

    def update_from_event(self, event):
        """
        Takes a raw event (e.g., from screenpipe) and updates the current world state.
        Event should be a dict containing timestamp, app_name, window_title, ocr_text, etc.
        """
        self.state["timestamp"] = event.get("timestamp", datetime.now().isoformat())
        
        if "app_name" in event and event["app_name"]:
            self.state["active_application"] = event["app_name"]
            
        if "window_title" in event and event["window_title"]:
            self.state["active_window_title"] = event["window_title"]
            # Basic heuristic for current project based on VSCode/Cursor window titles
            if "Visual Studio Code" in event["window_title"] or "Cursor" in event["window_title"]:
                # Often formatted as "file - project_folder - Editor"
                parts = event["window_title"].split(" - ")
                if len(parts) >= 2:
                    self.state["current_project"] = parts[1]
                    
        if "ocr_text" in event and event["ocr_text"]:
            self.state["recent_ocr"].append(event["ocr_text"])
            # Keep only the last 10 OCR readings to avoid blowing up the state
            if len(self.state["recent_ocr"]) > 10:
                self.state["recent_ocr"].pop(0)

        return self.state

    def get_state(self):
        return self.state
