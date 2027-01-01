#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
PicoLog1000 series tango device server

"""
import json
import sys, os
import time

from picosdk.constants import PICO_STATUS_LOOKUP

if os.path.realpath('../TangoUtils') not in sys.path: sys.path.append(os.path.realpath('../TangoUtils'))

import numpy
import tango
from tango import AttrQuality, AttrWriteType, DispLevel, DevState
from tango.server import attribute, command

from TangoServerPrototype import TangoServerPrototype, thread_safe_per_instance
from log_exception import log_exception
from TangoUtils import split_attribute_name

from PicoLog1000 import *

# try:
    # import debugpy
# except:
    # pass


def empty_array(xy='y'):
    if xy == 'y':
        return numpy.zeros(0, dtype=numpy.uint16)
    else:
        return numpy.zeros(0, dtype=numpy.float32)


def name_from_number(n: int, xy='y'):
    return 'chan%s%02i' % (xy, n)


MAX_DATA_ARRAY_SIZE = 1000000
MAX_ADC_VALUE = 4095
MAX_ADC_CHANNELS = 16
DEFAULT_RECORD_US = 1000
RECONNECT_WAIT = 5.0

def list_from_str(input_str, max_channels=MAX_ADC_CHANNELS):
    max_items = 16
    try:
        raw = json.loads(input_str)
    except (TypeError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    channels = []
    for item in raw:
        try:
            ival = int(item)
            if not isinstance(item, bool) and 1 <= ival <= max_channels:
                if len(channels) < max_items and ival not in channels:
                    channels.append(ival)
        except:
            pass 
    return channels


class PicoPyServerError(Exception):
    pass


@thread_safe_per_instance
class PicoPyServer(TangoServerPrototype):
    server_version_value = '6.0'
    # v6.0 tread safe for each procerure call
    server_name_value = 'PicoLog1000 series Tango device server'
    device_list = []
    default_config = {'channel_record_time_us': 100000, 'points_per_channel': 1000, 'channels': '[1]'}

    # scalar attributes
    picolog_type = attribute(label="type", dtype=str,
                             display_level=DispLevel.OPERATOR,
                             access=AttrWriteType.READ,
                             unit="", format="%s",
                             doc="Type of PicoLog1000 series device")

    picolog_info = attribute(label="picolog_info", dtype=str,
                     display_level=DispLevel.EXPERT,
                     access=AttrWriteType.READ,
                     unit="", format="%s",
                     doc="Info of PicoLog1000 series device")

    ping = attribute(label="ping_time", dtype=float,
                     display_level=DispLevel.OPERATOR,
                     access=AttrWriteType.READ,
                     unit="s", format="%f",
                     doc="PicoLog Ping time in seconds")

    scale = attribute(label="scale", dtype=float,
                      display_level=DispLevel.OPERATOR,
                      access=AttrWriteType.READ,
                      unit="V", format="%f",
                      doc="Volts per ADC quantum")

    trigger = attribute(label="trigger", dtype=float,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="", format="%10.0f",
                        doc="Trigger index")

    overflow = attribute(label="overflow", dtype=int,
                         display_level=DispLevel.OPERATOR,
                         access=AttrWriteType.READ,
                         unit="", format="%d",
                         doc="Is there overflow in recorded data")

    sampling = attribute(label="sampling", dtype=float,
                         display_level=DispLevel.OPERATOR,
                         access=AttrWriteType.READ,
                         unit="ms", format="%f",
                         doc="Sampling in milliseconds")

    record_in_progress = attribute(label="record_in_progress", dtype=bool,
                                   display_level=DispLevel.OPERATOR,
                                   access=AttrWriteType.READ_WRITE,
                                   unit="", format="",
                                   doc="Is record operation in progress")

    time_shift = attribute(label="start_time_shift", dtype=str,
                          display_level=DispLevel.OPERATOR,
                          access=AttrWriteType.READ_WRITE,
                          unit="ms", format="%s",
                          doc="Time shift for all counts, ms")

    data_ready = attribute(label="data_ready", dtype=bool,
                           display_level=DispLevel.OPERATOR,
                           access=AttrWriteType.READ,
                           unit="", format="",
                           doc="Is data ready for reading")

    channel_record_time_us = attribute(label="channel_record_time", dtype=int,
                                       min_value=10,
                                       display_level=DispLevel.OPERATOR,
                                       access=AttrWriteType.READ_WRITE,
                                       unit="mks", format="%9d",
                                       doc="Channel record time in microseconds")

    points_per_channel = attribute(label="points_per_channel", dtype=int,
                                   min_value=1,
                                   max_value=MAX_DATA_ARRAY_SIZE,
                                   display_level=DispLevel.OPERATOR,
                                   access=AttrWriteType.READ_WRITE,
                                   unit="", format="%9d",
                                   doc="Points per channel")

    channels = attribute(label="channels", dtype=str,
                         display_level=DispLevel.OPERATOR,
                         access=AttrWriteType.READ_WRITE,
                         unit="", format="%s",
                         doc='Channels list - json format string like "[1, 2, 5]"')

    start_time = attribute(label="start_time", dtype=float,
                           display_level=DispLevel.OPERATOR,
                           access=AttrWriteType.READ,
                           unit="s", format="%f",
                           doc="Recording start time - UNIX seconds")

    stop_time = attribute(label="stop_time", dtype=float,
                          display_level=DispLevel.OPERATOR,
                          access=AttrWriteType.READ,
                          unit="s", format="%f",
                          doc="Recording stop time - UNIX seconds")

    # region Y channels
    # Channel numbering starts from 1 !!! (according manufacturer manuals and API)
    # channels for recorded ADC samples [ADC quantae] --  16-bit unsigned integers
    chany01 = attribute(label="Channel_01", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 01 data. 16 bit integers. Volts = data * standard_units")
    chany02 = attribute(label="Channel_02", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 02 data. 16 bit integers. Volts = data * standard_units")
    chany03 = attribute(label="Channel_03", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 03 data. 16 bit integers. Volts = data * standard_units")
    chany04 = attribute(label="Channel_04", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 04 data. 16 bit integers. Volts = data * standard_units")
    chany05 = attribute(label="Channel_05", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 05 data. 16 bit integers. Volts = data * standard_units")
    chany06 = attribute(label="Channel_06", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 06 data. 16 bit integers. Volts = data * standard_units")
    chany07 = attribute(label="Channel_07", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 07 data. 16 bit integers. Volts = data * standard_units")
    chany08 = attribute(label="Channel_08", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 08 data. 16 bit integers. Volts = data * standard_units")
    chany09 = attribute(label="Channel_09", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 09 data. 16 bit integers. Volts = data * standard_units")
    chany10 = attribute(label="Channel_10", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 10 data. 16 bit integers. Volts = data * standard_units")
    chany11 = attribute(label="Channel_11", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 11 data. 16 bit integers. Volts = data * standard_units")
    chany12 = attribute(label="Channel_12", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 12 data. 16 bit integers. Volts = data * standard_units")
    chany13 = attribute(label="Channel_13", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 13 data. 16 bit integers. Volts = data * standard_units")
    chany14 = attribute(label="Channel_14", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 14 data. 16 bit integers. Volts = data * standard_units")
    chany15 = attribute(label="Channel_15", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 15 data. 16 bit integers. Volts = data * standard_units")
    chany16 = attribute(label="Channel_16", dtype=[numpy.uint16],
                        min_value=0,
                        max_value=MAX_ADC_VALUE,
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="V", format="%5.3f",
                        doc="Channel 16 data. 16 bit integers. Volts = data * standard_units")
    # endregion

    # region X channels
    # channels for ADC count times [ms]  --  32-bit floats
    chanx01 = attribute(label="Channel_01_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 01 counts. 32 bit floats in ms")
    chanx02 = attribute(label="Channel_02_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 02 counts. 32 bit floats in ms")
    chanx03 = attribute(label="Channel_03_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 03 counts. 32 bit floats in ms")
    chanx04 = attribute(label="Channel_04_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 04 counts. 32 bit floats in ms")
    chanx05 = attribute(label="Channel_05_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 05 counts. 32 bit floats in ms")
    chanx06 = attribute(label="Channel_06_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 06 counts. 32 bit floats in ms")
    chanx07 = attribute(label="Channel_07_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 07 counts. 32 bit floats in ms")
    chanx08 = attribute(label="Channel_08_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 08 counts. 32 bit floats in ms")
    chanx09 = attribute(label="Channel_09_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 09 counts. 32 bit floats in ms")
    chanx10 = attribute(label="Channel_10_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 10 counts. 32 bit floats in ms")
    chanx11 = attribute(label="Channel_11_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 11 counts. 32 bit floats in ms")
    chanx12 = attribute(label="Channel_12_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 12 counts. 32 bit floats in ms")
    chanx13 = attribute(label="Channel_13_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 13 counts. 32 bit floats in ms")
    chanx14 = attribute(label="Channel_14_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 14 counts. 32 bit floats in ms")
    chanx15 = attribute(label="Channel_15_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 15 counts. 32 bit floats in ms")
    chanx16 = attribute(label="Channel_16_times", dtype=[numpy.float32],
                        max_dim_x=MAX_DATA_ARRAY_SIZE,
                        max_dim_y=0,
                        display_level=DispLevel.OPERATOR,
                        access=AttrWriteType.READ,
                        unit="ms", format="%5.3f",
                        doc="Times for channel 16 counts. 32 bit floats in ms")
    # endregion

    # raw data for all channels
    raw_data = attribute(label="raw_data", dtype=[[numpy.uint16]],
                         max_dim_y=MAX_ADC_CHANNELS,
                         max_dim_x=MAX_DATA_ARRAY_SIZE,
                         min_value=0,
                         max_value=MAX_ADC_VALUE,
                         display_level=DispLevel.EXPERT,
                         access=AttrWriteType.READ,
                         unit="V", format="%f",
                         doc="Raw data from ADC for all channels. 16 bit integers, Volts = data * standard_units")

    # timings for all  channels 32-bit floats in ms
    times = attribute(label="times", dtype=[[numpy.float32]],
                      max_dim_y=MAX_ADC_CHANNELS,
                      max_dim_x=MAX_DATA_ARRAY_SIZE,
                      display_level=DispLevel.EXPERT,
                      access=AttrWriteType.READ,
                      unit="ms", format="%f",
                      doc="ADC acquisition times for all channels. 32 bit floats in ms")

    def init_device(self):
        
        # if "debugpy" in sys.modules: debugpy.debug_this_thread()
        
        #self.picolog = PicoLog1000()
        self.device_type_str = "Unknown PicoLog device"
        self.device_name = ''
        self.time_shift_value = ''
        self.time_shift_time = 0.0
        self.time_shift_dp = None
        self.record_initiated = False
        self.data_ready_value = False
        self.init_result = None
        self.reconnect_enabled = False
        self.reconnect_timeout = time.time() + 5.0
        self.reconnect_count = 3
        # trigger
        self.trigger_enabled = 0        #
        self.trigger_auto = 0           #
        self.trigger_auto_ms = 0        #
        self.trigger_channel = 1        # 1 to 16(12)
        self.trigger_direction = 0      # 0 - raising, 1 - falling
        self.trigger_threshold = 2048   # ADC quanta
        self.trigger_hysteresis = 100   # ADC quanta
        self.trigger_delay = 10.0       # persent from the record
        # set logger and device proxy in super and then call self.set_config()
        super().init_device()       # call self.set_config()
        if self not in PicoPyServer.device_list:
            PicoPyServer.device_list.append(self)
        self.log_level.set_write_value(logging.getLevelName(self.logger.getEffectiveLevel()))
        self.configure_tango_logging()
        self.pre = '%s %s ' % (self.device_name, self.device_type_str)
        self.set_status('Initialized')

    def set_config(self):
        super().set_config()
        try:
            self.device_name = self.get_name()
            self.set_state(DevState.INIT)
            self.set_status('Initialization')
            self.reconnect_enabled = self.config.get('auto_reconnect', True)
            # create PicoLog1000 device
            self.picolog = PicoLog1000()
            # change PicoLog1000 logger to class logger
            self.picolog.logger = self.logger
            # open PicoLog1000 device
            self.picolog.open()
            self.set_state(DevState.OPEN)
            self.set_status('PicoLog has been opened')
            self.picolog.get_info()
            self.device_type_str = self.picolog.info['PICO_VARIANT_INFO']
            try:
                self.max_channels = int(self.device_type_str[-2:])
            except KeyboardInterrupt:
                raise
            except:
                self.info('Cannot determine number of channels, 16 will be set')
                self.max_channels = 16
            try:
                self.bits = int(self.device_type_str[-4:-2])
            except KeyboardInterrupt:
                raise
            except:
                self.info('Cannot determine number of bits, 12 will be set')
                self.bits = 12
            self.max_adc = 2 ** self.bits
            self.read_config_from_properties()
            self.apply_config()
            self.init_result = None
            msg = '%s %s has been initialized' % (self.device_name, self.device_type_str)
            self.info(msg)
            self.set_state(DevState.STANDBY)
            self.set_status('PicoLog has been initialized successfully')
        except Exception as ex:
            self.init_result = ex
            msg = log_exception(self, 'Exception initiating PicoLog %s', self.device_name)
            self.set_state(DevState.FAULT)
            self.set_status(msg)
            return False
        return True

    def delete_device(self):
        if not hasattr(self, 'picolog') or self.picolog is None:
            self.record_initiated = False
            self.data_ready_value = False
            self.set_state(DevState.DISABLE)
            self.set_status('PicoLog has been deleted')
            return
        try:
            self.picolog.stop()
        except KeyboardInterrupt:
            raise
        except:
            log_exception(exc_info=False)
        try:
            self.picolog.close()
        except KeyboardInterrupt:
            raise
        except:
            log_exception(exc_info=False)
        self.record_initiated = False
        self.data_ready_value = False
        self.set_state(DevState.DISABLE)
        self.set_status('PicoLog has been deleted')
        msg = '%s PicoLog has been deleted' % self.device_name
        self.info(msg)

    # ***********************************************************
    #   Attribute R/W functions
    #
    def read_picolog_type(self):
        return self.device_type_str

    def read_picolog_info(self):
        result = str(self.picolog.info)
        result = result.replace(r'\x00', '')
        return result

    def read_time_shift(self):
        # debugpy.debug_this_thread()
        self.time_shift_value = self.config.get('time_shift', '0.0')
        self.time_shift_time = 0.0
        fvalue = 0.0        
        try:
            self.time_shift_time = float(self.time_shift_value)
        except:
            try:
                dev, attr = split_attribute_name(self.time_shift_value)
                self.time_shift_dp = tango.DeviceProxy(dev)
                t_0 = time.time()
                result = self.time_shift_dp.read_attribute(attr)
                t_1 = time.time()
                value = result.value
                t_a = result.time.totime()
                deltat = t_a - (t_0 + t_1)/2.
                self.debug(f'From attribute {self.time_shift_value}: value {value} time: {t_a} reading time: {t_1 - t_0} deltat: {deltat}')
                self.debug(f'Clock difference  {deltat * 1e3} ms')
                fvalue = self.picolog.recording_end_time - float(value) - self.picolog.record_us * 1e-6 + deltat
                if abs(fvalue) < 3.6e3:
                    self.time_shift_time = fvalue * 1000. # convert to ms
                else:
                    self.debug(f'Correction time too big {fvalue}')
            except:
                log_exception('Wrong format for time_shift or device is unreadable')
        # self.debug(f'time shift time {self.time_shift_time} {self.picolog.record_us * 1e-6} {fvalue}')
        return str(self.time_shift_time)

    def write_time_shift(self, value):
        self.time_shift_value = str(value)
        self.config['time_shift'] = self.time_shift_value
        self.write_config_to_properties()
        self.read_time_shift() 

    def read_ping(self):
        try:
            v = self.picolog.ping()
            return v
        except KeyboardInterrupt:
            raise
        except:
            log_exception(self, '%s Ping error' % self.device_name, level=logging.INFO)
        self.reconnect()
        return -1.0

    def read_scale(self):
        return self.picolog.scale

    def read_trigger(self):
        return self.picolog.trigger

    def read_overflow(self):
        return self.picolog.overflow

    def read_sampling(self):
        return self.picolog.sampling

    def read_record_in_progress(self):
        return self.record_initiated

    def write_record_in_progress(self, value: bool):
        if value:
            if self.record_initiated:
                return
            else:
                self.start_recording()
        else:
            if self.record_initiated:
                self.stop_recording()
            else:
                return

    def read_data_ready(self):
        return self.data_ready_value

    def read_channel_record_time_us(self):
        return self.picolog.record_us

    def write_channel_record_time_us(self, value):
        last = self.config.get('channel_record_time_us', 1000000)
        if self.record_initiated:
            self.info('Writing forbidden till the end of recording')
            self.channel_record_time_us.set_write_value(last)
            self.set_status('Writing forbidden till the end of recording')
            return
        try:
            self.config['channel_record_time_us'] = int(value)
            self.set_sampling()
        except KeyboardInterrupt:
            raise
        except:
            self.config['channel_record_time_us'] = last
            log_exception(self, 'Incorrect channel_record_time_us')
        self.write_config_to_properties()

    def read_points_per_channel(self):
        return self.picolog.points

    def write_points_per_channel(self, value):
        last = self.config.get('points_per_channel', 1000)
        if self.record_initiated:
            self.info('Writing forbidden till the end of recording')
            self.points_per_channel.set_write_value(last)
            self.set_status('Writing forbidden till the end of recording')
            return
        try:
            self.config['points_per_channel'] = int(value)
            self.set_sampling()
        except KeyboardInterrupt:
            raise
        except:
            self.config['points_per_channel'] = last
            log_exception(self, 'Incorrect points_per_channel')
        self.write_config_to_properties()

    def read_channels(self):
        return str(self.picolog.channels)

    def write_channels(self, value):
        last = self.config.get('channels', '[1]')
        channels_list = list_from_str(str(value))[:self.max_channels]
        if len(channels_list) <= 0:
            self.warning('Channels list empty. Record declined')
            self.channels.set_write_value(last)
            return
        if self.record_initiated:
            self.info('Writing forbidden till the end of recording')
            self.channels.set_write_value(last)
            self.set_status('Writing forbidden till the end of recording')
            return
        try:
            self.config['channels'] = str(channels_list)
            self.set_sampling()
            self.channels.set_write_value(self.config['channels'])
        except KeyboardInterrupt:
            raise
        except:
            self.config['channels'] = last
            log_exception(self, 'Incorrect channels value')
        self.write_config_to_properties()

    def read_start_time(self):
        return self.picolog.recording_start_time

    def read_remained_time(self):
        if not self.record_initiated:
            return 0.0
        v = self.picolog.recording_start_time + (self.picolog.record_us * 1e-6) - time.time()
        return max(v, 0)

    def read_stop_time(self):
        return self.picolog.recording_end_time

    # read channel helper function
    def read_channel_data(self, channel: int, xy: str = 'y'):
        channel_name = name_from_number(channel, xy)
        if not hasattr(self, channel_name):
            msg = '%s Read for unknown channel %s' % (self.device_name, channel_name)
            self.info(msg)
            return empty_array(xy)
        channel_attribute = getattr(self, channel_name)
        if channel not in self.picolog.channels:
            channel_attribute.set_quality(AttrQuality.ATTR_INVALID)
            msg = '%s Channel %s is not set for measurements' % (self.device_name, channel_name)
            self.info(msg)
            return empty_array(xy)
        if not self.read_data_ready():
            channel_attribute.set_quality(AttrQuality.ATTR_INVALID)
            msg = '%s Data is not ready for %s' % (self.device_name, channel_name)
            self.info(msg)
            return empty_array(xy)
        channel_index = self.picolog.channels.index(channel)
        if 'x' == xy[0].lower():
            td = self.config.get('trigger_delay', 0.0)
            trigger_offset = 1.0e-3 * self.read_channel_record_time_us() * td / 100.0
            # print(trigger_offset, 1.0e-3 * self.read_channel_record_time_us(), self.read_trigger(), self.read_points_per_channel())
            data = self.picolog.times[channel_index, :] + (trigger_offset + float(self.read_time_shift())) 
        else:
            data = self.picolog.data[channel_index, :]
        self.debug('%s Reading %s %s', self.device_name, channel_name, data.shape)
        channel_attribute.set_quality(AttrQuality.ATTR_VALID)
        return data

    # region chany read functions
    def read_chany01(self):
        return self.read_channel_data(1)

    def read_chany02(self):
        return self.read_channel_data(2)

    def read_chany03(self):
        return self.read_channel_data(3)

    def read_chany04(self):
        return self.read_channel_data(4)

    def read_chany05(self):
        return self.read_channel_data(5)

    def read_chany06(self):
        return self.read_channel_data(6)

    def read_chany07(self):
        return self.read_channel_data(7)

    def read_chany08(self):
        return self.read_channel_data(8)

    def read_chany09(self):
        return self.read_channel_data(9)

    def read_chany10(self):
        return self.read_channel_data(10)

    def read_chany11(self):
        return self.read_channel_data(11)

    def read_chany12(self):
        return self.read_channel_data(12)

    def read_chany13(self):
        return self.read_channel_data(13)

    def read_chany14(self):
        return self.read_channel_data(14)

    def read_chany15(self):
        return self.read_channel_data(15)

    def read_chany16(self):
        return self.read_channel_data(16)
    # endregion

    # region chanx read functions
    def read_chanx01(self):
        return self.read_channel_data(1, xy='x')

    def read_chanx02(self):
        return self.read_channel_data(2, xy='x')

    def read_chanx03(self):
        return self.read_channel_data(3, xy='x')

    def read_chanx04(self):
        return self.read_channel_data(4, xy='x')

    def read_chanx05(self):
        return self.read_channel_data(5, xy='x')

    def read_chanx06(self):
        return self.read_channel_data(6, xy='x')

    def read_chanx07(self):
        return self.read_channel_data(7, xy='x')

    def read_chanx08(self):
        return self.read_channel_data(8, xy='x')

    def read_chanx09(self):
        return self.read_channel_data(9, xy='x')

    def read_chanx10(self):
        return self.read_channel_data(10, xy='x')

    def read_chanx11(self):
        return self.read_channel_data(11, xy='x')

    def read_chanx12(self):
        return self.read_channel_data(12, xy='x')

    def read_chanx13(self):
        return self.read_channel_data(13, xy='x')

    def read_chanx14(self):
        return self.read_channel_data(14, xy='x')

    def read_chanx15(self):
        return self.read_channel_data(15, xy='x')

    def read_chanx16(self):
        return self.read_channel_data(16, xy='x')
    # endregion

    def read_raw_data(self):
        if self.data_ready_value:
            self.debug('%s Reading raw_data %s', self.device_name, self.picolog.data.shape)
            self.raw_data.set_quality(AttrQuality.ATTR_VALID)
            return self.picolog.data
        else:
            msg = '%s Data is not ready' % self.device_name
            self.warning(msg)
            self.raw_data.set_quality(AttrQuality.ATTR_INVALID)
            return numpy.zeros((0, 0), dtype=numpy.uint16)

    def read_times(self):
        if self.data_ready_value:
            self.debug('%s Reading time array %s', self.device_name, self.picolog.times.shape)
            self.times.set_quality(AttrQuality.ATTR_VALID)
            return self.picolog.times
        else:
            self.times.set_quality(AttrQuality.ATTR_INVALID)
            msg = '%s Times array is not ready' % self.device_name
            self.warning(msg)
            return numpy.zeros((0, 0), dtype=numpy.float32)

    def aling_timings(self, channels=[1], points_per_channel=1000, record_time_mks=None, sampling_mks=None):
        nc = len(channels)
        total_points = points_per_channel * nc
        if sampling_mks is not None:
            record_time_mks = total_points * sampling_mks
        else:
            if record_time_mks is not None:
                sampling_mks = record_time_mks / total_points
            else:
                self.error('Unset parameter')
                return total_points * 10, 10
        return record_time_mks, sampling_mks

    # ***********************************************************
    #   Commands
    #
    @command(dtype_in=None, dtype_out=bool)
    def ready(self):
        try:
            self.assert_picolog_open()
            if self.picolog.ready():
                self.set_state(DevState.STANDBY)
                self.set_status('Data ready')
                return True
            return False
        except KeyboardInterrupt:
            raise
        except:
            log_exception(self, '%s Readiness query error', self.device_name, level=logging.WARNING)
            self.set_state(DevState.FAULT)
            self.set_status('Readiness query error')
        return False

    @command(dtype_in=int, dtype_out=bool)
    def _start(self, value=0):
        try:
            self.assert_picolog_open()
            if value > 0:
                if self.record_initiated:
                    msg = '%s Can not start - record in progress' % self.device_name
                    self.info(msg)
                    return False
            self.picolog.start_recording()
            self.record_initiated = True
            self.data_ready_value = False
            self.set_state(DevState.RUNNING)
            self.set_status('Recording is in progress')
            msg = '%s Recording started' % self.device_name
            self.info(msg)
            return True
        except KeyboardInterrupt:
            raise
        except:
            self.record_initiated = False
            self.set_state(DevState.FAULT)
            self.set_status('Recording start fault')
            log_exception(self, '%s Recording start error' % self.device_name, level=logging.WARNING)
            return False

    @command(dtype_in=None, dtype_out=bool)
    def start_recording(self):
        if self.record_initiated:
            self.info("Start recording refused - Record in progress")
            return False
        self.apply_config()
        # self.stop_recording()
        return self._start()

    @command(dtype_in=None)
    def apply_config(self):
        self.read_config_from_properties(default=PicoPyServer.default_config)
        # set channels for measurements, sampling interval, number of points for channel, creates data arrays
        self.set_sampling()
        # set additional properties for channels:
        self.configure_channels()
        # set trigger
        self.set_trigger()
        self.time_shift_value = self.config.get('time_shift', '0.0')
        self.time_shift.set_write_value(self.time_shift_value)

    @command(dtype_in=None)
    def stop_recording(self):
        try:
            self.picolog.stop()
            self.set_state(DevState.STANDBY)
            self.set_status('Recording has been stopped')
            self.info('%s Recording has been stopped' % self.device_name)
        except KeyboardInterrupt:
            raise
        except:
            self.set_state(DevState.FAULT)
            self.set_status('Recording stop error')
            log_exception(self, '%s Recording stop error' % self.device_name, level=logging.WARNING)
        self.record_initiated = False
        self.data_ready_value = False

    def assert_proxy(self):
        if not hasattr(self, 'device_proxy') or self.device_proxy is None:
            self.device_proxy = tango.DeviceProxy(self.device_name)

    def assert_picolog_open(self):
        if self.picolog.opened:
            status = PICO_STATUS_LOOKUP.get(self.picolog.last_status, 'UNKNOWN')
            if status == 'PICO_OK' or status == 'PICO_BUSY':
                return True
            if status == 'PICO_NOT_RESPONDING' or status == 'PICO_NOT_FOUND':
                self.info('Picolog disconnected')
                self.picolog.opened = False
                self.record_initiated = False
                self.data_ready_value = False
                self.reconnect()
                if not self.picolog.opened:
                    raise PicoPyServerError('Can not open Picolog')
                return True
            self.info('Picolog returned %s ' % status)
            if status == 'PICO_INVALID_PARAMETER':
                return True
            if status == 'PICO_DRIVER_FUNCTION':
                return True
            raise PicoPyServerError('Wrong Picolog status %s ' % status)
        else:
            self.record_initiated = False
            self.data_ready_value = False
            self.reconnect()
            if not self.picolog.opened:
                raise PicoPyServerError('Can not open Picolog')
            return False

    def set_channel_properties(self, channel, props=None):
        try:
            attrib = channel
            if isinstance(channel, int):
                attrib = getattr(self, name_from_number(channel))
            elif isinstance(channel, str):
                attrib = getattr(self, str(channel))
            if props is None:
                props = {}
            prop = attrib.get_properties()
            try:
                for p in props:
                    if hasattr(prop, p):
                        setattr(prop, p, props[p])
            except KeyboardInterrupt:
                raise
            except:
                log_exception()
                pass
            attrib.set_properties(prop)
        except KeyboardInterrupt:
            raise
        except:
            log_exception(self, 'Properties set error')

    def configure_channels(self):
        for i in range(1, 17):
            self.set_channel_properties(name_from_number(i), {'standard_unit': self.picolog.scale})
            pr = {'display_unit': 1.0, 'standard_unit': 1.0}
            mv = (self.picolog.points - 1) * self.picolog.sampling
            if mv > 0:
                pr['max_value'] = mv
            self.set_channel_properties(name_from_number(i, xy='x'), pr)
        self.set_channel_properties(self.raw_data)
        self.channel_record_time_us.set_write_value(int(self.config['channel_record_time_us']))
        self.points_per_channel.set_write_value(int(self.config['points_per_channel']))
        self.channels.set_write_value(str(self.config['channels']))
        self.record_in_progress.set_write_value(self.record_initiated)

    def set_sampling(self, channels_list: list|None = None, points: int|None =None, record_us: int|None =None):
        try:
            self.assert_picolog_open()
            # strict control of args
            if channels_list is None:
                channels_list = list_from_str(self.config.get('channels', '[1]'))
            else:
                channels_list = list(channels_list)
            if points is None:
                points = int(self.config.get('points_per_channel', 1000))
            else:
                points = int(points)
            if record_us is None:
                record_us = int(self.config.get('channel_record_time_us', DEFAULT_RECORD_US))
            else:
                record_us = int(record_us)
            self.picolog.set_timing(channels_list, points, record_us)
            self.data_ready_value = False
            if self.config['channel_record_time_us'] != record_us:
                self.channel_record_time_us.set_quality(AttrQuality.ATTR_INVALID)
                # self.channel_record_time_us.set_write_value(int(self.config['channel_record_time_us']))
            self.config['channel_record_time_us'] = self.picolog.record_us
            self.properties['channel_record_time_us'] = self.config['channel_record_time_us']
            if self.config['points_per_channel'] != points:
                # self.points_per_channel.set_write_value(int(self.config['points_per_channel']))
                self.points_per_channel.set_quality(AttrQuality.ATTR_INVALID)
            self.config['points_per_channel'] = self.picolog.points
            self.properties['points_per_channel'] = self.config['points_per_channel']
            # self.points_per_channel.set_write_value(int(self.config['points_per_channel']))
        except:
            log_exception()

    def set_trigger(self):
        try:
            self.assert_picolog_open()
            # read trigger parameters
            self.trigger_enabled = self.config.get('trigger_enabled', 0)
            self.trigger_auto = self.config.get('trigger_auto', 0)
            self.trigger_auto_ms = self.config.get('trigger_auto_ms', 0)
            self.trigger_channel = self.config.get('trigger_channel', 1)
            self.trigger_direction = self.config.get('trigger_direction', 0)
            self.trigger_threshold = self.config.get('trigger_threshold', 2048)
            self.trigger_hysteresis = self.config.get('trigger_hysteresis', 100)
            self.trigger_delay = self.config.get('trigger_delay', 10.0)
            # set trigger
            self.picolog.set_trigger(self.trigger_enabled, self.trigger_channel,
                                     self.trigger_direction, self.trigger_threshold,
                                     self.trigger_hysteresis, self.trigger_delay,
                                     self.trigger_auto, self.trigger_auto_ms)
        except:
            log_exception(exc_info=False)

    def read(self):
        if not self.record_initiated:
            return False
        try:
            self.assert_picolog_open()
            if self.picolog.ready():
                if not self.picolog.read():
                    self.set_state(DevState.FAULT)
                    self.set_status('Data read error')
                    return None
                self.record_initiated = False
                self.data_ready_value = True
                self.info('%s Data has been read' % self.device_name)
                self.set_state(DevState.STANDBY)
                self.set_status('Data is ready')
                return None
            return None
        except KeyboardInterrupt:
            raise
        except:
            self.record_initiated = False
            self.set_state(DevState.FAULT)
            self.set_status('Data read error')
            log_exception(self, '%s Reading data error' % self.device_name, level=logging.WARNING)
            return None

    def reconnect(self):
        if not self.reconnect_enabled:
            self.debug('Reconnection disabled')
            return
        # self.reconnect_count -= 1
        # if self.reconnect_count > 0:
            # return
        if time.time() - self.reconnect_timeout <= 0.0:
            return
        self.debug('Reconnecting ...')
        # self.reconnect_count = 3
        self.reconnect_timeout = time.time() + RECONNECT_WAIT
        self.delete_device()
        self.init_device()
        if self.picolog.opened:
            self.set_state(DevState.STANDBY)
            self.set_status('Reconnected successfully')
            self.info('Reconnected successfully')
        else:
            self.set_state(DevState.FAULT)
            self.set_status('Reconnection Error')
            self.warning('Reconnection Error')


def looping():
    global t0
    time.sleep(0.010)
    check_open = (time.time() - t0) > 1.0
    if check_open:
        t0 = time.time()
    for dev in PicoPyServer.device_list:
        time.sleep(0.001)
        if check_open:
            try:
                dev.assert_picolog_open()
            except:
                log_exception('Error: %s not opened' % dev.device_name, level=logging.WARNING, exc_info=False)
        if dev.record_initiated:
            try:
                if dev.ready():
                    dev.read()
                    msg = '%s Recording finished, data is ready' % dev.device_name
                    dev.logger.info(msg)
            except KeyboardInterrupt:
                raise
            except Exception:
                log_exception(dev.logger, '%s Reading data error' % dev.device_name, level=logging.WARNING)
        # if not dev.tango_logging:
        #     dev.configure_tango_logging()
    # PicoPyServer.logger.debug('loop end')


def post_init_callback(server: PicoPyServer):
    # server.logger.debug('enter')
    # util = server.Util()
    pass


if __name__ == "__main__":
    t0 = time.time()
    # PicoPyServer.run_server(event_loop=looping, post_init_callback=post_init_callback)
    PicoPyServer.run_server(event_loop=looping)
