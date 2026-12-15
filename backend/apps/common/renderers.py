from decimal import Decimal

from rest_framework.renderers import JSONRenderer
from rest_framework.utils.encoders import JSONEncoder


class MoneyJSONEncoder(JSONEncoder):
    """Amounts always leave the API as exact strings ("2150.00"), never as floats."""

    def default(self, obj):
        if isinstance(obj, Decimal):
            return str(obj)
        return super().default(obj)


class MoneyJSONRenderer(JSONRenderer):
    encoder_class = MoneyJSONEncoder
