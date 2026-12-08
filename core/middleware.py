from django.http import JsonResponse
from django.shortcuts import render

from core import mongo


class MongoUnavailableMiddleware:
    """Convert MongoDB connection failures into a friendly 503 page / JSON error."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        detail = None
        if isinstance(exception, mongo.MongoUnavailable):
            detail = exception.detail
        else:
            try:
                from pymongo.errors import PyMongoError

                if isinstance(exception, PyMongoError):
                    detail = f"{type(exception).__name__}: {str(exception)[:300]}"
                    mongo.reset_connection()  # force a clean reconnect next time
            except ImportError:  # pragma: no cover
                pass
        if detail is None:
            return None
        if "/api/" in request.path:
            return JsonResponse({"ok": False, "error": "mongodb_unavailable", "detail": detail,
                                 "message": "MongoDB is unavailable. Start MongoDB or check MONGODB_URI in .env."}, status=503)
        return render(request, "core/mongo_error.html", {"detail": detail}, status=503)
