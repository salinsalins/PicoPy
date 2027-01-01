#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys
import time
import ctypes
import logging

import numpy as np

if os.path.realpath('../TangoUtils') not in sys.path: sys.path.append(os.path.realpath('../TangoUtils'))

from config_logger import config_logger
from log_exception import log_exception
from picosdk.constants import PICO_STATUS
from picosdk.errors import ClosedDeviceError, PicoSDKCtypesError
from picosdk.pl1000 import pl1000
from picosdk.functions import assert_pico_ok

MAX_CAPTURE_SIZE = 1000000
US_LIMIT = 8096

class PicoLog1000:
    # config_logger
    # logger = logging.getLogger(__qualname__)
    # logger.propagate = False
    # # logger.setLevel(logging.DEBUG)
    # logger_f_str = '%(asctime)s,%(msecs)3d %(levelname)-7s %(filename)s %(funcName)s(%(lineno)s) %(message)s'
    # logger_log_formatter = logging.Formatter(logger_f_str, datefmt='%H:%M:%S')
    # logger_console_handler = logging.StreamHandler()
    # logger_console_handler.setFormatter(logger_log_formatter)
    # logger.addHandler(logger_console_handler)

    def __init__(self):
        self.logger = config_logger()
        self.logger.setLevel(logging.DEBUG)
        #
        self.handle = None
        self.opened = False
        self.last_status = None
        #
        self.range = 2.5  # [V] max value of input voltage
        self.max_adc = 4096  # [V] max ADC value corresponding to max input voltage
        self.scale = self.range / self.max_adc  # Volts per ADC quantum
        self.channels = []
        self.points = 1
        self.record_us = 10
        self.sampling = 0.010
        #
        self.trigger_enabled = 0
        self.trigger_channel = "PL1000_CHANNEL_1"
        self.trigger_edge = 0
        self.trigger_threshold = 2048
        self.trigger_hysteresis = 100
        self.trigger_delay = 10.0
        self.trigger_auto = False
        self.trigger_ms = 1000
        #
        self.data = None
        self.times = None
        self.timeout = None
        self.overflow = 0
        self.trigger = 0
        self.info = {}
        self.max_channels = 16
        self.bits = 12
        #
        self.recording_start_time = 0.0
        self.recording_end_time = 0.0
        self.record_in_progress = False
        self.read_time = 0.0
        #
        self.reconnect_enabled = False
        self.reconnect_timeout = 1.0
        self.reconnect_count = 3
        # self.u = pl1000.list_units()

    # def __del__(self):
    #     pass

    def open(self):
        try:
            self.handle = ctypes.c_int16()
            self.last_status = pl1000.pl1000OpenUnit(ctypes.byref(self.handle))
            assert_pico_ok(self.last_status)
            max_count = ctypes.c_uint16(0)
            self.last_status = pl1000.pl1000MaxValue(self.handle, ctypes.byref(max_count))
            assert_pico_ok(self.last_status)
            self.max_adc = max_count.value
            self.scale = self.range / self.max_adc
            self.opened = True
            self.get_info()
            # assert_pico_ok(self.last_status)
            self.device_type_str = self.info.get('PICO_VARIANT_INFO', '')
            self.max_channels = 16
            self.bits = 12
            try:
                self.max_channels = int(self.device_type_str[-2:])
                self.bits = int(self.device_type_str[-4:-2])
            except:
                self.logger.warning('PicoLog: Device type unknown %s', self.device_type_str)
            self.logger.info('PicoLog: %s has been opened', self.device_type_str)
        except:
            self.opened = False
            log_exception('Can not open picolog', exc_info=False)
        return self.opened

    def assert_open(self):
        if self.handle is None or not self.opened:
            raise ClosedDeviceError("PicoLog is not opened")
        # !!!!
        # pl1000.pl1000SetInterval does not return correct status if Picolog is disconnected
        # self.ping() return -1.0 and correct status 'PICO_NOT_RESPONDING'
        # !!!!
        if self.ping() < 0.0:
            assert_pico_ok(self.last_status)
        # !!!!
        # handle = ctypes.c_int16()
        # progress = ctypes.c_int16()
        # complete = ctypes.c_int16()
        # stat = pl.pl1000OpenUnitProgress(ctypes.byref(handle), ctypes.byref(progress), ctypes.byref(complete))
        # assert_pico_ok(stat)
        # print('progress', handle, progress.value, complete.value)
        return True

    def get_info(self, request=None):
        try:
            self.assert_open()
        except:
            log_exception(exc_info=False)
        if isinstance(request, str):
            sources = {request: pl1000.PICO_INFO[request]}
        elif request is None:
            sources = pl1000.PICO_INFO
        else:
            sources = {a: pl1000.PICO_INFO[a] for a in request}
        length = ctypes.c_int16(10)
        for i in sources:
            self.info[i] = ''
            v = pl1000.PICO_INFO[i]
            try:
                self.last_status = pl1000.pl1000GetUnitInfo(self.handle, None, length,
                                                            ctypes.byref(length), v)
                out_info = (ctypes.c_int8 * length.value)()
                self.last_status = pl1000.pl1000GetUnitInfo(self.handle, out_info, length.value,
                                                            ctypes.byref(length), v)
                assert_pico_ok(self.last_status)
                for j in range(len(out_info) - 1):
                    if out_info[j] == 0:
                        break
                    self.info[i] += chr(out_info[j])
            except KeyboardInterrupt:
                raise
            except:
                pass
        return {a: self.info[a] for a in sources}

    def set_do(self, do_number, do_value):
        self.assert_open()
        self.last_status = pl1000.pl1000SetDo(self.handle, ctypes.c_int16(do_value), ctypes.c_int16(do_number))
        assert_pico_ok(self.last_status)

    def get_single_value(self, channel):
        self.assert_open()
        result = ctypes.c_uint16(0)
        self.last_status = pl1000.pl1000GetSingle(self.handle, ctypes.c_int16(channel), ctypes.byref(result))
        assert_pico_ok(self.last_status)
        return result.value

    def get_max_value(self):
        self.assert_open()
        result = ctypes.c_uint16(0)
        self.last_status = pl1000.pl1000MaxValue(self.handle, ctypes.byref(result))
        assert_pico_ok(self.last_status)
        return result.value

    def set_pulse_width(self, period, cycle):
        self.assert_open()
        self.last_status = pl1000.pl1000SetPulseWidth(self.handle, ctypes.c_int16(period), ctypes.c_int8(cycle))
        assert_pico_ok(self.last_status)

    def check_pico_ok(self, status=None):
        if status is None:
            status = self.last_status
        return status == PICO_STATUS['PICO_OK']

    def check_limits(self, n_channels, points_per_channel: int, total_record_time: int):
        flag = True
        nc = n_channels
        if not isinstance(n_channels, int):
            nc = len(n_channels)
        if nc <= 0 or nc > 16:
            self.logger.warning('Channels can not be < 1 or > 16')
            return flag, n_channels, points_per_channel, total_record_time
        if points_per_channel <= 0:
            self.logger.warning('Points per channel must be greater than zero')
            return False, n_channels, points_per_channel, total_record_time
        total_points = nc * points_per_channel
        if total_points > MAX_CAPTURE_SIZE:
            self.logger.error('Too many points requested - truncated fo %s' % MAX_CAPTURE_SIZE)
            points_per_channel = MAX_CAPTURE_SIZE // nc
            total_points = nc * points_per_channel
            flag = False
        interval = float(total_record_time) / total_points
        if (total_points <= US_LIMIT and interval < 1.0) or (total_points > US_LIMIT and interval < 10.0):
            flag = False
            self.logger.warning('Requested recording is too fast - corrected to minimum')
            if total_points <= US_LIMIT:
                interval = 1.0
            if total_points > US_LIMIT:
                interval = 10.0
            total_record_time = int(total_points * interval)
        return flag, n_channels, points_per_channel, total_record_time

    def set_timing(self, channels: list, channel_points: int, channel_record_us: int):
        try:
            channels = [int(v) for v in channels]
            cp = int(channel_points)
            cr = int(channel_record_us)
        except:
            self.logger.error('Wrong parameters for set_timing')
            return channels, channel_points, channel_record_us
        nc = len(channels)
        if nc <= 0 or nc > 16:
            self.logger.error('Cannot be 0 or less channels')
            return None, cp, cr
        if cp <= 0:
            self.logger.error('Points per channel must be greater than zero')
            return None, cp, cr
        if cr <= 0:
            self.logger.error('Channel record time must be greater than zero')
            return None, cp, cr
        total_points = nc * cp
        if total_points > MAX_CAPTURE_SIZE:
            cp = MAX_CAPTURE_SIZE // nc
            total_points = nc * cp
            self.logger.warning('Too many points requested - truncated to %s' % total_points)
        interval = cr // total_points
        cr = total_points * interval
        if (total_points <= US_LIMIT and interval < 1) or (total_points > US_LIMIT and interval < 10):
            if total_points <= US_LIMIT:
                interval = 1
            else:
                interval = 10
            self.logger.warning('Requested recording is too fast - interval corrected to %s us', interval)
            cr = total_points * interval
        self.logger.debug('Correrced value of parameters nc=%s cp=%s cr=%s', nc, cp, cr)
        self.assert_open()
        cnls = (ctypes.c_int16 * nc)()
        for i in range(nc):
            cnls[i] = channels[i]
        t_us = ctypes.c_uint32(cr)
        n = ctypes.c_uint32(cp)
        self.last_status = pl1000.pl1000SetInterval(self.handle, ctypes.byref(t_us),
                                                    n, ctypes.byref(cnls), nc)
        assert_pico_ok(self.last_status)
        self.channels = channels
        self.points = n.value
        self.record_us = t_us.value
        if self.points != cp:
            self.logger.warning('PicoLog: number of points corrected from %s to %s us',
                                cp, self.points)
            cp = n.value
        if self.record_us != cr:
            self.logger.warning('PicoLog: channel record time corrected from %s to %s us',
                                cr, self.record_us)
            cr = t_us.value
        self.sampling = self.record_us / self.points / 1000.0
        self.logger.debug('\n             PicoLog Timing: %s channels %s; \n             sampling %s mks; %s points; record duration %s mks',
                          len(self.channels), self.channels, self.sampling, self.points, self.record_us)
        # create and fill arrays for data and timing
        self.data = np.empty((len(self.channels), self.points), dtype=np.uint16, order='F')
        self.times = np.empty(self.data.shape, dtype=np.float32)
        self.t = np.linspace(0.0, (self.points - 1) * self.sampling, self.points, dtype=np.float32)
        # correct timing for channels
        for i in range(len(self.channels)):
            self.times[i, :] = self.t + (i * self.sampling / len(self.channels))
        # drop array for gc
        self.t = None
        return nc, cp, cr

    def set_timing_2(self, channels: list, points_per_channel: int, sampling_mks: int):
        try:
            channels = [int(v) for v in channels]
            ppc = int(points_per_channel)
            sm = int(sampling_mks)
        except:
            self.logger.error('Wrong parameters for set_timing')
            return False
        nc = len(channels)
        if nc <= 0 or nc > 16:
            self.logger.error('Incorrect number of channels')
            return False
        if ppc <= 0:
            self.logger.error('Points per channel must be greater than zero')
            return False
        if sm <= 0:
            self.logger.error('Sampling must be greater than zero')
            return False
        total_points = nc * ppc
        if total_points > MAX_CAPTURE_SIZE:
            ppc = MAX_CAPTURE_SIZE // nc
            total_points = nc * ppc
            self.logger.warning('Too many record points - truncated to %s' % total_points)
        if (total_points <= US_LIMIT and sm < 1) or (total_points > US_LIMIT and sm < 10):
            if total_points <= US_LIMIT:
                sm = 1
            else:
                sm = 10
            self.logger.warning('Requested recording is too fast - sampling corrected to %s mks', sm)
        record_time_mks = total_points * sm
        cnls = (ctypes.c_int16 * nc)()
        for i in range(nc):
            cnls[i] = channels[i]
        t = ctypes.c_uint32(record_time_mks)
        n = ctypes.c_uint32(ppc)
        self.assert_open()
        self.last_status = pl1000.pl1000SetInterval(self.handle, ctypes.byref(t),
                                                    n, ctypes.byref(cnls), nc)
        assert_pico_ok(self.last_status)
        self.channels = channels
        self.points = n.value
        self.record_us = t.value
        if self.points != ppc:
            self.logger.warning('PicoLog: number of points corrected from %s to %s',
                                ppc, self.points)
        if self.record_us != record_time_mks:
            self.logger.warning('PicoLog: record time corrected from %s to %s mks',
                                record_time_mks, self.record_us)
        self.sampling = float(sm) / 1000.0
        self.logger.debug('\n             PicoLog Timing: %s channels %s; \n             sampling %s mks; %s points; record duration %s mks',
                          len(self.channels), self.channels, int(self.sampling), self.points, self.record_us)
        # create and fill arrays for data and timing
        self.data = np.empty((len(self.channels), self.points), dtype=np.uint16, order='F')
        self.times = np.empty(self.data.shape, dtype=np.float32)
        self.t = np.linspace(0.0, (self.points - 1) * self.sampling, self.points, dtype=np.float32)
        # correct timing for channels
        for i in range(len(self.channels)):
            self.times[i, :] = self.t + (i * self.sampling / len(self.channels))
        return True
    
    def start_recording(self, n_values=None, mode="BM_SINGLE"):
        # start data recording
        self.assert_open()
        if isinstance(mode, str):
            m = pl1000.PL1000_BLOCK_METHOD[mode]
        else:
            m = mode
        if n_values is None:
            n = ctypes.c_uint32(self.points)
        elif not isinstance(n_values, ctypes.c_uint32):
            n = ctypes.c_uint32(n_values)
        else:
            n = n_values
        self.last_status = pl1000.pl1000Run(self.handle, n, m)
        assert_pico_ok(self.last_status)
        self.recording_start_time = time.time()
        self.overflow = 0
        self.recording_end_time = 0.0
        self.read_time = 0.0

    def ready(self):
        try:
            self.assert_open()
            ready = ctypes.c_int16(0)
            t1 = time.time()
            self.last_status = pl1000.pl1000Ready(self.handle, ctypes.byref(ready))
            t2 = time.time()
            assert_pico_ok(self.last_status)
            if ready.value:
                # if self.recording_end_time == 0.0:
                self.recording_end_time = (t1 + t2) / 2.0
            return ready.value
        except PicoSDKCtypesError:
            if self.last_status == PICO_STATUS['PICO_DRIVER_FUNCTION']:
                return False
            log_exception()
        return False

    def wait_result(self, timeout=None, use_timer=None):
        # fast check
        if self.ready():
            return True
        # timer check
        if use_timer is None:
            use_timer = True
            dt = 0.1
            t1 = time.time()
            time.sleep(dt)
            t2 = time.time()
            if (t2 - t1) < 0.9 * dt:
                self.logger.debug("Incorrect timer operation")
                use_timer = False
        if timeout is None:
            timeout = self.record_us * 1.1e-6 + 0.05
        t0 = time.time()
        i = 0
        while not self.ready():
            if not use_timer:
                time.sleep(dt)
                i += 1
                if i*dt > timeout:
                    return False
            else:
                if (time.time() - t0) > timeout:
                    return False
        return True

    def read(self, wait=0.0):
        if wait > 0.0:
            ready = self.wait_result(wait)
        else:
            ready = self.ready()
        if not ready:
            self.logger.warning('PicoLog: read - device is not ready')
            return False
        overflow = ctypes.c_uint16()
        trigger = ctypes.c_uint32()
        n = ctypes.c_uint32(self.points)
        self.last_status = pl1000.pl1000GetValues(self.handle, self.data.ctypes, ctypes.byref(n),
                                                  ctypes.byref(overflow), ctypes.byref(trigger))
        assert_pico_ok(self.last_status)
        self.read_time = time.time()
        self.overflow = overflow.value
        self.trigger = trigger.value
        if self.points != n.value:
            self.logger.warning('PicoLog: data partial reading %s of %s', n.value, self.points)
        return True

    def close(self):
        if not self.opened or self.handle is None:
            self.opened = False
            self.handle = None
            return
        try:
            self.last_status = pl1000.pl1000CloseUnit(self.handle)
            assert_pico_ok(self.last_status)
        finally:
            self.opened = False
            self.handle = None

    def stop(self):
        self.assert_open()
        self.last_status = pl1000.pl1000Stop(self.handle)
        try:
            assert_pico_ok(self.last_status)
        except PicoSDKCtypesError as ex:
            if self.last_status == PICO_STATUS['PICO_DRIVER_FUNCTION']:
                return
            raise
        except:
            raise


    def set_trigger(self, enabled=0, channel: int|str ="PL1000_CHANNEL_1", edge=0,
                    threshold=2048, hysteresis=100, delay_percent=10.0,
                    auto_trigger=False, auto_ms=1000):
        self.assert_open()
        if isinstance(channel, str):
            channel = pl1000.PL1000Inputs[channel]
        self.last_status = pl1000.pl1000SetTrigger(self.handle, ctypes.c_uint16(int(enabled)),
                                                   ctypes.c_uint16(int(auto_trigger)), ctypes.c_uint16(int(auto_ms)),
                                                   ctypes.c_uint16(int(channel)), ctypes.c_uint16(int(edge)),
                                                   ctypes.c_uint16(int(threshold)), ctypes.c_uint16(int(hysteresis)),
                                                   delay_percent)
        assert_pico_ok(self.last_status)
        self.trigger_enabled = enabled
        self.trigger_channel = channel
        self.trigger_edge = edge
        self.trigger_threshold = threshold
        self.trigger_hysteresis = hysteresis
        self.trigger_delay = delay_percent
        self.trigger_auto = auto_trigger
        self.trigger_ms = auto_ms

    def ping(self):
        t0 = time.time()
        self.last_status = pl1000.pl1000PingUnit(self.handle)
        if self.last_status == pl1000.PICO_STATUS['PICO_OK'] or \
                self.last_status == pl1000.PICO_STATUS['PICO_BUSY']:
            return time.time() - t0
        else:
            return -1.0

    def reconnect(self):
        if not self.reconnect_enabled:
            return
        if self.last_status != pl1000.PICO_STATUS['PICO_NOT_FOUND']:
            return
        # self.reconnect_count -= 1
        # if self.reconnect_count > 0:
            # return
        if time.time() - self.reconnect_timeout < 0.0:
            return
        self.reconnect_timeout = time.time() + 5.0
        try:
            status1 = pl1000.pl1000Stop(self.handle)
            status2 = pl1000.pl1000CloseUnit(self.handle)
            self.open()
            self.set_timing(self.channels, self.points, self.record_us)
            self.set_trigger(self.trigger_enabled, self.trigger_channel, self.trigger_edge,
                             self.trigger_threshold, self.trigger_hysteresis, self.trigger_delay,
                             self.trigger_auto, self.trigger_ms)
            self.reconnect_count = 3
            self.opened = True
        except KeyboardInterrupt:
            raise
        except:
            self.opened = False


#
# class FakePicoLog1000(PicoLog1000):
#
#     def ready(self, wait=False, timeout=None):
#         self.assert_open()
#         self.last_status = pl1000.PICO_STATUS['PICO_OK']
#         return True
#
#     def read(self, wait=False):
#         self.assert_open()
#         if wait:
#             self.ready(True)
#         if not self.ready():
#             self.logger.warning('Read on not ready device')
#         self.last_status = pl1000.PICO_STATUS['PICO_OK']
#         self.read_time = time.time()
#         self.overflow = 0
#         self.trigger = 100
#
#     def close(self):
#         self.last_status = pl1000.PICO_STATUS['PICO_OK']
#
#     def stop(self):
#         self.assert_open()
#         self.last_status = pl1000.PICO_STATUS['PICO_OK']
#
#     def set_trigger(self, enabled=False, channel="PL1000_CHANNEL_1", edge=0,
#                     threshold=2048, hysteresis=100, delay_percent=10.0,
#                     auto_trigger=False, auto_ms=1000):
#         self.assert_open()
#         if isinstance(channel, str):
#             channel = pl1000.PL1000Inputs[channel]
#         self.last_status = pl1000.PICO_STATUS['PICO_OK']
#
#     def ping(self):
#         t0 = time.time()
#         self.last_status = pl1000.PICO_STATUS['PICO_OK']
#         return time.time() - t0
#
import math


def to_fraction(
    x: float,
    max_denominator: int = 1_000_000,
    tol: float = 1e-12,
) -> tuple[int, int]:
    if not math.isfinite(x):
        raise ValueError("x must be finite")
    if max_denominator < 1:
        raise ValueError("max_denominator must be >= 1")

    sign = -1 if x < 0 else 1
    target = abs(x)
    val = target

    p_prev, p_curr = 0, 1
    q_prev, q_curr = 1, 0

    while True:
        a = math.floor(val)
        p_next = a * p_curr + p_prev
        q_next = a * q_curr + q_prev

        if q_next > max_denominator:
            k = (max_denominator - q_prev) // q_curr
            p_sem = k * p_curr + p_prev
            q_sem = k * q_curr + q_prev
            if q_sem > 0 and abs(target - p_sem / q_sem) < abs(target - p_curr / q_curr):
                return sign * p_sem, q_sem
            return sign * p_curr, q_curr

        p_prev, p_curr = p_curr, p_next
        q_prev, q_curr = q_curr, q_next

        rem = val - a
        if rem <= tol or abs(target - p_curr / q_curr) <= tol:
            return sign * p_curr, q_curr

        val = 1.0 / rem


if __name__ == "__main__":
    pl = PicoLog1000()
    pl.open()
    channel_points = 1000
    channel_record_us = 200000
    # pl.set_timing([1, 2, 3, 4], channel_points, channel_record_us)
    pl.set_timing_2([1, 2, 3, 4], channel_points, 20)
    pl.set_trigger(0, 1, 0, threshold=1024, delay_percent=-50.0)
    t0 = time.time()
    pl.start_recording()
    pl.wait_result()
    pl.read()
    print('Reading completed in', time.time() - t0, 'seconds')

    # channels  = [1]
    # nc = len(channels)
    # cnls = (ctypes.c_int16 * nc)()
    # for i in range(nc):
    #     cnls[i] = channels[i]
    # for i1 in range(20, 100, 1):
    #     # i1 -> sampling, 0.5*mks
    #     for i2 in range(10000, 10100, 1):
    #         # i2 -> number of points
    #         # nn = ctypes.c_uint32(1000)
    #         # tt = ctypes.c_uint32(1000)
    #         # status = pl1000.pl1000SetInterval(pl.handle, ctypes.byref(tt),
    #                 # nn, ctypes.byref(cnls), nc)
    #         # t0 = i1 * i2 // 2
    #         t0 = -(-i1 * i2 // 2)
    #         n0 = i2
    #         t1 = ctypes.c_uint32(t0)
    #         n1 = ctypes.c_uint32(n0)
    #         status = pl1000.pl1000SetInterval(pl.handle, ctypes.byref(t1),
    #                 n1, ctypes.byref(cnls), nc)
    #         n2 = n1.value
    #         t2 = t1.value
    #         if t0 != t2 or n0 != n2:
    #             print('t= ', t0, t2, ';  n= ', n0, n2)


    pl.close()

    # exit(0)

    import matplotlib.pyplot as plt

    for i in range(len(pl.channels)):
        plt.plot(pl.times[i, :], pl.data[i, :] * pl.scale * 1000)
    plt.xlabel('Time (ms)')
    plt.ylabel('Voltage (mV)')
    plt.legend([str(i) for i in pl.channels])
    plt.show()
