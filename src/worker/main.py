import taskiq_fastapi

from src.background import jobs as background_jobs
from src.canvases import tasks as canvas_tasks
from src.conversations import tasks as conversation_tasks
from src.core.log_noise import quiet_http_clients
from src.core.tasks.broker import broker
from src.documents import tasks as document_tasks

from . import health as health_tasks

TASK_MODULES = (health_tasks, conversation_tasks, document_tasks, background_jobs, canvas_tasks)

quiet_http_clients()
taskiq_fastapi.init(broker, "src.fastapi.main:app")
