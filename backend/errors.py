"""What the browser is told when a request fails unexpectedly: never the error's
own text (it can hold SQL, file paths or a model's reply), which goes to the log"""
import traceback

from flask import jsonify
from werkzeug.exceptions import HTTPException

SERVER_ERROR = 'Something went wrong. The server log has the details.'


class UserError(Exception):
    """An error whose message is written for the person using the app"""


def server_error(e):
    """The response for a route's catch-all `except Exception as e`"""
    if isinstance(e, HTTPException):  # abort() inside the try: 401 stays a 401
        return jsonify({'error': e.description}), e.code
    traceback.print_exception(e)
    return jsonify({'error': str(e) if isinstance(e, UserError) else SERVER_ERROR}), 500
