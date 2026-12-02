"""Live occupancy and explicitly synthetic completed-day samples."""
from datetime import timedelta
from rest_framework.response import Response
from .auth_views import AuthAPIView
from .permissions import CanViewDashboard
from .stock_views import snapshot


class DashboardView(AuthAPIView):
    permission_classes = [CanViewDashboard]

    def get(self, request):
        current = snapshot()
        today = current['server_time'].date()  # Server timestamps use UTC.
        samples = []
        for days_ago in range(7, 0, -1):
            day = today - timedelta(days=days_ago)
            occupied = (day.toordinal() * 7 + 3) % 25
            samples.append({'date': day.isoformat(), 'occupied': occupied, 'free': 24 - occupied})
        return Response({'data': {
            'current': {**current['counts'], 'revision': current['revision']},
            'server_time': current['server_time'],
            'history': {'source': 'synthetic_samples_v1', 'timezone': 'UTC',
                        'period': {'start': samples[0]['date'], 'end': samples[-1]['date']},
                        'samples': samples},
        }})
