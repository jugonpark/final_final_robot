"""Actual RobotSession with in-memory stationary firmware-shaped telemetry. No UDP."""
import copy
import json
import time


class StationaryWire:
    def __init__(self,log):
        self.log=log;self.last=None;self.received=0;self.next_rx=0;self.closed=False
        self.motion_attempts=0
    def bind(self,*a):pass
    def setblocking(self,*a):pass
    def settimeout(self,*a):pass
    def close(self):self.closed=True
    def sendto(self,raw,target):
        packet=json.loads(raw)
        if packet['type'] not in ('stop','heartbeat'):
            self.motion_attempts+=1;self.log.emit('forbidden_mock_motion_attempt',packet=packet)
        assert packet['type'] in ('stop','heartbeat'),'Motion is forbidden even in this stationary transport test'
        self.last=packet;self.received=time.monotonic()
        self.log.emit('mock_tx',packet=packet,target=target)
        return len(raw)
    def recvfrom(self,size):
        now=time.monotonic()
        if not self.last or now<self.next_rx:raise BlockingIOError()
        self.next_rx=now+.1;c=self.last
        data=dict(type='telemetry',boot_id=42,uptime_ms=int(now*1000)%2**32,session_id=c['session_id'],last_seq=c['seq'],
            command_age_ms=int((now-self.received)*1000),mode='NETWORK',state='STOPPED',fault='NONE',
            goal_reached=False,goal_active=False,cmd_vx=0,cmd_vy=0,cmd_w=0,wheel_pwm=[0,0,0],wheel_speed=[0,0,0],
            wheel_target=[0,0,0],encoder_count=[0,0,0],motion_id=None,goal_target_cm=None,goal_progress_cm=None,
            remaining_cm=None,lateral_error_cm=None,overshoot_cm=None,hardware_profile='BREADBOARD',firmware_version='SIMPLE_V2',pinmap_revision='BREADBOARD_GPIO_V1')
        self.log.emit('mock_rx',packet=data)
        return json.dumps(data).encode(),('127.0.0.1',8888)


def attach(lab):
    from python_controller.communication.robot_session import RobotSession
    cfg=copy.deepcopy(lab.cfg);cfg['communication']['host']='127.0.0.1'
    wire=StationaryWire(lab.log)
    session=RobotSession(cfg,socket_factory=lambda *a:wire,evidence_source='PHASE4_MEMORY_ONLY')
    session.safety=lab.radar;session.configure_owner('DIRECT_CONTROL')
    original=session.tick;last=[None]
    def tick():
        original();state=session.snapshot()
        if state['stop_verified'] and state['stop_requested_at']!=last[0]:
            last[0]=state['stop_requested_at'];lab.log.emit('mock_stop',ms=(time.monotonic()-last[0])*1000,seq=state['stop_seq'])
    session.tick=tick
    lab.engine.request('ESTOP')
    lab.engine.client=session;lab.engine.client_owner='DIRECT_CONTROL'
    lab.engine.c.estop_latched=True  # Preserve a stop latch throughout this no-motion test.
    session.start()
    lab.log.emit('mock_attached',scope='actual RobotSession, stationary protocol-v1 memory transport, no physical UDP')
    return session,wire
