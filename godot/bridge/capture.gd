extends Logger

var mutex := Mutex.new()
var errors: Array = []

func _log_error(function: String, file: String, line: int, code: String, rationale: String, _editor_notify: bool, error_type: int, _script_backtraces: Array[ScriptBacktrace]) -> void:
	if error_type == ERROR_TYPE_WARNING:
		return
	mutex.lock()
	if errors.size() < 50:
		errors.append({"function": function, "file": file, "line": line, "code": code, "message": rationale})
	mutex.unlock()

func snapshot() -> Array:
	mutex.lock()
	var result := errors.duplicate(true)
	mutex.unlock()
	return result
