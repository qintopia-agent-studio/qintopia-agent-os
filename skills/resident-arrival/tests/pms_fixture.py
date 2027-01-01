import copy
import hashlib
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import threading


class OrderSource:
    def __init__(self, source, arrival, building, index):
        self.mode, self.reads = 'same', []
        wire = json.loads((Path(__file__).resolve().parents[3] / 'workflows/resident-welcome/fixtures/order-projection.json').read_text())
        wire.update(source_instance=source, order_id=f'synthetic-order-{index}', stay_id=f'synthetic-stay-{index}', order_revision='2',
                    stay_status='PLANNED', fulfillment_state='NOT_CHECKED_IN',
                    occupants=[{'occupant_id': f'synthetic-occupant-{index}', 'role': 'PRIMARY', 'registration_state': 'active'}])
        dates = {'arrival_date': arrival, 'departure_date': (datetime.fromisoformat(arrival) + timedelta(days=4)).date().isoformat()}
        wire['effective_arrangement'].update(dates)
        wire['effective_arrangement']['intervals'][0].update(dates, building_code=building)
        wire['read_context'].update(business_date=(datetime.fromisoformat(arrival) - timedelta(days=2)).date().isoformat(),
                                    temporal_state='NOT_STARTED', current_interval=None)
        self.wire = wire
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                valid = (self.path == f'/api/v1/integrations/agent-os/orders/synthetic-order-{index}?propertyId=fixture-property'
                         and self.headers.get('Authorization') == 'Bearer simulated-read-only')
                owner.reads.append((owner.mode, valid))
                if not valid or owner.mode == 'unavailable':
                    self.send_error(503)
                    return
                body = json.dumps(owner.response()).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(('127.0.0.1', 0), Handler)
        self.root = f'http://127.0.0.1:{self.server.server_port}/'
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def check_in(self):
        self.wire.update(order_revision="3", stay_status="IN_HOUSE", fulfillment_state="IN_HOUSE")
        interval = self.wire["effective_arrangement"]["intervals"][0]
        self.wire["read_context"].update(business_date=interval["arrival_date"], temporal_state="IN_HOUSE_TODAY",
            current_interval={k: interval[k] for k in ("segment_id", "inventory_unit_id", "arrival_date", "departure_date")})

    def response(self):
        value = copy.deepcopy(self.wire)
        now = datetime.now(timezone.utc)
        value['observed_at'] = (now - timedelta(minutes=2) if self.mode == 'stale' else now).isoformat()
        if self.mode == 'new_revision':
            value['order_revision'] = str(int(value['order_revision']) + 1)
        if self.mode == 'moved':
            value['effective_arrangement']['intervals'][0]['building_code'] = '二栋'
        if self.mode == 'cancelled':
            value.update(stay_status='CANCELLED', fulfillment_state='CANCELLED')
            value['effective_arrangement']['presentation'] = 'BEFORE_CANCELLATION'
            value['read_context']['temporal_state'] = 'TERMINAL'
        stable = {k: v for k, v in value.items() if k not in ('projection_hash', 'observed_at', 'read_context')}
        value['projection_hash'] = hashlib.sha256(json.dumps(stable, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        return value

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
