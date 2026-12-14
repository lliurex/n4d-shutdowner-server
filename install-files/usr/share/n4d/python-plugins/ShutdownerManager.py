#!/usr/bin/python3
import sys
import os
import threading
import subprocess
import copy
import time
import n4d.server.core as n4dcore
import n4d.responses
import n4d.client
import re
import pyinotify
from pathlib import Path

class _FileEventHandler(pyinotify.ProcessEvent):
	
	def __init__(self, target_name, callback):
		
		super().__init__()
		self.target_name = target_name
		self.callback = callback
		
	#def __init__
		
	def process_IN_CLOSE_WRITE(self, event):
		if event.name == self.target_name:
			self.callback()
			
	#def process_IN_CLOSE_WRITE
			
	def process_IN_MOVED_TO(self, event):
		if event.name == self.target_name:
			self.callback()
			
	#def process_IN_MOVED_TO
			
#class _FileEventHandler

class ShutdownerManager:
	
	NATFREE_STARTUP = True

	def __init__(self):
		
		self.core=n4dcore.Core.get_core()
		self.adi_cron_file = Path("/etc/cron.d/lliurex-shutdowner-adi")
		self.adi_cron_custom_file = Path("/etc/cron.d/lliurex-shutdowner-adi-custom")
		self.client_cron_file = Path("/etc/cron.d/lliurex-shutdowner")
		self.desktop_cron_file = Path("/etc/cron.d/lliurex-shutdowner-desktop")
		self.override_shutdown_token = Path("/etc/lliurex-shutdowner/client-override_shutdown.token")
		self.is_adi = False
		self.is_adi_client = False
		self._notifier = None
		self.target_file = "/run/n4d/clients/clients.json"

		self._check_flavour()

		if self.is_adi:
			ShutdownerManager.NATFREE_STARTUP = False
		
	#def init

	def startup(self,options):

		reset_var = False
		
		if self.is_adi_client:
			try:
				ret = self.core.delete_variable("SHUTDOWNER")
			except Exception as e:
				pass
			
			self.desktop_cron_file.unlink(missing_ok=True)
			self.adi_cron_file.unlink(missing_ok=True)
			self.adi_cron_custom_file.unlink(missing_ok=True)

		else:
			if self.is_adi:
				if self.desktop_cron_file.exists() or self.client_cron_file.exists():
					self._remove_cron_files(True)
					reset_var = True
			else:
				if self.adi_cron_custom_file.exists() or self.adi_cron_file.exists() or self.client_cron_file.exists():
					self._remove_cron_files(True)
					reset_var = True
			
			self._startup(reset_var)

	#def startup

	def _startup(self,reset_var=False):
		
		if reset_var:
			try:
				self.initialize_variable()
				self.core.set_variable("SHUTDOWNER",self.internal_variable)
				return
			except Exception as e:
				print(str(e))
				return

		self.internal_variable = self.core.get_variable("SHUTDOWNER").get('return',None)
		
		if self.internal_variable is None:
			try:
				self.initialize_variable()
				self.core.set_variable("SHUTDOWNER",self.internal_variable)
			except Exception as e:
				print(str(e))
		
		self.check_server_shutodown()

		if self.is_adi:
			self._start_file_watcher()
		
	#def _startup

	def _start_file_watcher(self):
		
		if self._notifier is not None and self._notifier.is_alive():
			return
			
		watch_dir = os.path.dirname(self.target_file)
		target_name = os.path.basename(self.target_file)
		
		if not os.path.exists(watch_dir):
			return
			
		wm = pyinotify.WatchManager()
		mask = pyinotify.IN_CLOSE_WRITE | pyinotify.IN_MOVED_TO
		handler = _FileEventHandler(target_name, self._on_target_file_changed)
		
		self._notifier = pyinotify.ThreadedNotifier(wm, handler)
		self._notifier.daemon = True
		self._notifier.start()
		
		wm.add_watch(watch_dir, mask, rec=False)
		
	#def start_file_watcher
		
	def _on_target_file_changed(self):
		
		try:
			self.core.variables_manager._notify_changes("SHUTDOWNER", self.internal_variable)
		except Exception as e:
			print(f"[ShutdownerManager]: on_target_file_changed error: {e}")
	
	#def _on_target_file_changed
	
	'''
	def _check_connection(self):
		
		delete_var = True

		if self.is_adi_client:
			self._startup()
			max_retry = 10
			time_to_check = 1
			time_count = 0
			count_retry = 1

			while True:
				if time_count >= time_to_check:
					delete_var = self._check_connection_with_adi()
					if delete_var:
						break
					else:
						if count_retry < max_retry:
							count_retry += 1
							time_count = 0
						else:
							break
				else:	
					time_count += 1
				
				time.sleep(1)
		
		if delete_var:
			try:
				ret = self.core.delete_variable("SHUTDOWNER")
			except:
				pass
		
	#def _check_connection
	'''

	def initialize_variable(self):
		
		self.internal_variable = {
			"cron_enabled": False,
			"cron_content": "",
			"shutdown_signal": 0.0,
			"cron_values": {
				"hour": 0,
				"minute": 0,
				"weekdays": [True]*5,
				"server_shutdown": False
			},
			"server_cron": {
				"custom_shutdown": False,
				"cron_server_content": "",
				"cron_server_values": {
					"hour": 0,
					"minute": 0,
					"weekdays": [True]*5
				}
			},
			"timestamp": time.time()
		}

	#def initialize_variable

	def check_variable(self,variable):

		schema = {
			"cron_enabled": bool,
			"cron_content": str,
			"shutdown_signal": float,
			"cron_values": {
				"hour": int,
				"minute": int,
				"weekdays": (list,5),
				"server_shutdown": bool
			},
			"server_cron": {
				"custom_shutdown": bool,
				"cron_server_content": str,
				"cron_server_values": {
					"hour": int,
					"minute": int,
					"weekdays": (list,5)
				}
			}
		}

		stack = [(variable,schema)]

		while stack:
			data, expected = stack.pop()

			if isinstance(expected,dict):
				if not isinstance(data,dict) or not expected.keys() <= data.keys():
					return False
				stack.extend((data[k],v) for k, v in expected.items())

			elif isinstance(expected,tuple):
				expected_type, expected_len = expected
				if not isinstance(data,expected_type) or len(data) != expected_len:
					return False

			else:
				if not isinstance(data,expected) or (expected is int and isinstance(data,bool)):
					return False

		return True

	#def check_variable

	def manual_client_list_check(self):

		self.core.check_clients()
		return n4d.responses.build_successful_call_response()
		
	#def manual_client_list_check

	def is_cron_enabled(self):
		
		ret = {}
		try:
			ret["status"] = self.internal_variable.get("cron_enabled")
			ret["msg"] = self.internal_variable.get("cron_content")
			
			if ret.get("status"):
				ret["cli_support"] = "enabled"
			else:
				ret["cli_support"] = "disabled"
		except:
			pass
		
		return n4d.responses.build_successful_call_response(ret)
		
	#def is_cron_enabled
	
	def is_server_shutdown_enabled(self):

		ret = {}
		try:
			ret["status"] = self.internal_variable.get("cron_values").get("server_shutdown")
			ret["msg"] = self.internal_variable.get("server_cron").get("cron_server_content")
			if ret["status"]:
				ret["cli_support"] = "enabled"
			else:
				ret["cli_support"] = "disabled"
			
			ret["custom_shutdown"] = self.internal_variable.get("server_cron").get("custom_shutdown")
		except:
			pass
		
		return n4d.responses.build_successful_call_response(ret)
		
	#def is_server_shutdown_enabled
	
	def update_shutdown_signal(self):
		
		self.internal_variable["shutdown_signal"] = time.time()
		self.internal_variable["timestamp"] = time.time()
		
		return self.save_variable()
		
	#def update_shutdown_signal

	def save_variable(self,variable=None):

		if variable is None:
			variable = copy.deepcopy(self.internal_variable)
		else:
			if not self.check_variable(variable):
				return n4d.responses.build_failed_call_response('',str("Variable does not have the expected structure"))
				
			variable["cron_content"] = variable.get("cron_content").replace("&gt;&gt;",">>")
			variable["server_cron"]["cron_server_content"] = variable.get("server_cron").get("cron_server_content").replace("&gt;&gt;",">>")
			variable["timestamp"] = time.time()
			self.internal_variable = copy.deepcopy(variable)
		
		self.check_server_shutodown()
		self.core.set_variable("SHUTDOWNER",variable)
	
		return n4d.responses.build_successful_call_response()
		
	#def save_variable

	def check_server_shutodown(self):

		if self.internal_variable.get("cron_enabled"):
			if self.is_adi:
				self.desktop_cron_file.unlink(missing_ok=True)

				if self.internal_variable.get("cron_values").get("server_shutdown"):
					if not self.internal_variable.get("server_cron").get("custom_shutdown"):
						tmp_cron_content = self.internal_variable.get("cron_content").replace("&gt;&gt;",">>")
						self.adi_cron_file.write_text(tmp_cron_content, encoding="utf-8")
						self.adi_cron_custom_file.unlink(missing_ok=True)
					else:
						self._create_cron_file()
						self.adi_cron_file.unlink(missing_ok=True)
				else:
					self._remove_cron_files()

			else:
				self._create_cron_file()
				self._remove_cron_files()
		else:
			self._remove_cron_files(True)

		return True

	def _create_cron_file(self):

		cron_command = "%s %s * * %s root %s >> /var/log/syslog\n"
		days = ""
		count = 1
		
		if self.is_adi:
			shutdown_cmd = "/usr/sbin/shutdown-server-lliurex"
			minute = self.internal_variable.get("server_cron").get("cron_server_values").get("minute")
			hour = self.internal_variable.get("server_cron").get("cron_server_values").get("hour")
			days_list = self.internal_variable.get("server_cron").get("cron_server_values").get("weekdays")
			file_to_write = self.adi_cron_custom_file

		else:
			shutdown_cmd = "/usr/sbin/shutdown-lliurex"
			minute = self.internal_variable.get("cron_values").get("minute")
			hour = self.internal_variable.get("cron_values").get("hour")
			days_list = self.internal_variable.get("cron_values").get("weekdays")
			file_to_write = self.desktop_cron_file
		

		for day in days_list:
			if day:
				days += "%s,"%count
			count += 1
			
		days = days.rstrip(",")

		cron_content = cron_command%(minute,hour,days,shutdown_cmd)
		cron_content = cron_content.replace("&gt;&gt;",">>")

		file_to_write.write_text(cron_content, encoding="utf-8")
	
	#def _create_cron_file

	def _remove_cron_files(self,all_files=False):

		if all_files:
			self.desktop_cron_file.unlink(missing_ok=True)

		self.adi_cron_custom_file.unlink(missing_ok=True)

		self.adi_cron_file.unlink(missing_ok=True)

		self.client_cron_file.unlink(missing_ok=True)

		self.override_shutdown_token.unlink(missing_ok=True)

	#def _remove_cron_files

	def _check_flavour(self):

		self.is_adi = False
		self.is_adi_client = False

		try:
			result = subprocess.run(
				['lliurex-version', '-v'],
				stdout=subprocess.PIPE,
				stderr=subprocess.PIPE,
				text=True,
				check=True
			)

			flavours = [x.strip() for x in result.stdout.split(',') if x.strip()]

			self.is_adi = any('adi' in item or 'pro' in item for item in flavours)
			
			if not self.is_adi:
				self.is_adi_client = any('alu' in item for item in flavours)

		except (subprocess.CalledProcessError, FileNotFoundError) as e:
			print(f"[ShutdownerManager]: Error checking LliureX version: {e}")
	
	#def _check_flavour


	def _check_connection_with_adi(self):

		try:
			client = n4d.client.Client('https://server:9779',timeout=10)
			test = client.ShutdownerManager.is_cron_enabled()
			return True
		except Exception as e:
			self.is_adi_client = False
			return False

	#def _check_connection_with_server

	'''
	def _update_internal_variable(self):

		if not self.desktop_cron_file.is_file():
			return

		try:
			content = self.desktop_cron_file.read_text(encoding="utf-8").splitlines()[0]
			parse_content = content.split()

			active_days = set(parse_content[4].split(","))
			tmp_weekdays = [str(day) in active_days for day in range(1,6)]
	
			self.internal_variable["cron_enabled"] = True
			self.internal_variable["cron_content"] = content.replace("&gt;&gt;",">>")
			self.internal_variable["cron_values"]["hour"] = int(parse_content[1])
			self.internal_variable["cron_values"]["minute"] = int(parse_content[0])
			self.internal_variable["cron_values"]["weekdays"] = tmp_weekdays
			self.internal_variable["timestamp"] = time.time()

			self.core.set_variable("SHUTDOWNER",self.internal_variable)
		except Exception:
			pass

	#def _update_internal_variable
	'''
	def cancel_shutdown(self):
		
		subprocess.run(["shutdown", "-c"])
		
	#def cancel_shutdown
	
#class ShutdownerManager
