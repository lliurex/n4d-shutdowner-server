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
		
		self.core = n4dcore.Core.get_core()
		self.cron_file = Path("/etc/cron.d/lliurex-shutdowner")
		self.thinclient_cron_file = Path("/etc/cron.d/lliurex-shutdowner-thinclients")
		self.server_cron_custom_file = Path("/etc/cron.d/lliurex-shutdowner-server")
		self.adi_cron_file = Path("/etc/cron.d/lliurex-shutdowner-adi")
		self.adi_cron_custom_file = Path("/etc/cron.d/lliurex-shutdowner-adi-custom")
		self.desktop_cron_file = Path("/etc/cron.d/lliurex-shutdowner-desktop")
		self.override_shutdown_token = Path("/etc/lliurex-shutdowner/client-override_shutdown.token")
		self.is_adi = False
		self.is_server = False
		self.is_desktop = False
		self.is_adi_client = False
		self.is_client = False
		self._notifier = None
		self.target_file = "/run/n4d/clients/clients.json"
		self._check_thread = None
		self._startup_lock = threading.Lock()

		self._check_flavour()

		if self.is_adi:
			ShutdownerManager.NATFREE_STARTUP=False
		
	#def init

	def startup(self,options):
		
		delete_var = False

		if self.is_client or self.is_adi_client:
			if self.is_desktop:
				with self._startup_lock:
					if self._check_thread is not None and self._check_thread.is_alive():
						return

					self._check_thread = threading.Thread(target = self._check_connection)
					self._check_thread.daemon = True
					self._check_thread.start()
			else:
				delete_var = True

				if self.is_adi_client:
					self._clean_cron_files(True,True,False)

			if delete_var:
				try:
					ret = self.core.delete_variable("SHUTDOWNER")
				except Exception as e:
					pass

				return

		else:
			self._startup()	

	#def startup
	
	def _startup(self):

		reset_var = False
		
		self.internal_variable = self.core.get_variable("SHUTDOWNER").get('return',None)
		
		if self.internal_variable is None:
			try:
				self.initialize_variable()
				self.core.set_variable("SHUTDOWNER",self.internal_variable)
				self.override_shutdown_token.unlink(missing_ok=True)
				self._clean_cron_files(True,True,True)
			except Exception as e:
				print(str(e))

		else:
			if self.is_adi:
				shutdown_server_active = self.internal_variable.get("cron_values").get("server_shutdown")
				shutdown_server_custom = self.internal_variable.get("server_cron").get("custom_shutdown")
				if shutdown_server_active:
					if shutdown_server_custom:
						if self.server_cron_custom_file.exists():
							self.server_cron_custom_file.rename(self.adi_cron_custom_file)
					else:
						if self.cron_file.exists():
							self.cron_file.rename(self.adi_cron_file)

					self.override_shutdown_token.unlink(missing_ok=True)
					self._clean_cron_files(False,True,True)

				else:
					if self.desktop_cron_file.exists() or self.cron_file.exists():
						reset_var = True

			elif self.is_desktop and not self.is_client:
				shutdown_active = self.internal_variable.get("cron_enabled")
				if shutdown_active and self.thinclient_cron_file.exists():
					self.thinclient_cron_file.rename(self.desktop_cron_file)
					self.override_shutdown_token.unlink(missing_ok=True)
					self._clean_cron_files(True,False,True)
				else:
					if self.adi_cron_file.exists() or self.adi_cron_custom_file.exists() or self.cron_file.exists():
						reset_var = True

			if reset_var:
				self.override_shutdown_token.unlink(missing_ok=True)
				self._clean_cron_files(True,True,True)

				try:
					self.initialize_variable()
					self.core.set_variable("SHUTDOWNER",self.internal_variable)
					return
				except Exception as e:
					print(str(e))
					return


		self.check_server_shutodown()

		if self.is_adi:
			self._start_file_watcher()
		
	#def _startup

	def _check_connection(self):
		
		delete_var = True

		max_retry = 10
		time_to_check = 1
		time_count = 0
		count_retry = 1

		while True:
			if time_count >= time_to_check:
				delete_var = self._check_connection_with_server()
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
		else:
			self._startup()
		
	#def _check_connection

	def _clean_cron_files(self,remove_adi,remove_desktop,remove_client):

		self.thinclient_cron_file.unlink(missing_ok=True)
		self.server_cron_custom_file.unlink(missing_ok=True)

		if remove_adi:
			self.adi_cron_file.unlink(missing_ok=True)
			self.adi_cron_custom_file.unlink(missing_ok=True)

		if remove_desktop:
			self.desktop_cron_file.unlink(missing_ok=True)

		if remove_client:
			self.cron_file.unlink(missing_ok=True)

	#def _clean_cron_files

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
			ret["msg"]  =self.internal_variable.get("server_cron").get("cron_server_content")
			
			if ret.get("status"):
				ret["cli_support"] = "enabled"
			else:
				ret["cli_support"] = "disabled"
			
			ret["custom_shutdown"] = self.internal_variable["server_cron"]["custom_shutdown"]	
		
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
			variable=copy.deepcopy(self.internal_variable)
		else:
			if not self.check_variable(variable):
				ret = {}
				ret["status"] = False
				ret["msg"] = "Variable does not have the expected structure"
				return n4d.responses.build_successful_call_response(ret)
				
			variable["cron_content"] = variable.get("cron_content").replace("&gt;&gt;",">>")
			variable["server_cron"]["cron_server_content"] = variable.get("server_cron").get("cron_server_content").replace("&gt;&gt;",">>")
			variable["timestamp"] = time.time()
			
			self.internal_variable=copy.deepcopy(variable)
		
		self.check_server_shutodown()
		self.core.set_variable("SHUTDOWNER",variable)
	
		return n4d.responses.build_successful_call_response()
		
	#def save_variable

	def check_server_shutodown(self):
			
		if self.internal_variable.get("cron_enabled"):
			if self.is_adi or self.is_server:
				self.desktop_cron_file.unlink(missing_ok=True)

				if self.internal_variable.get("cron_values").get("server_shutdown"):
					cron_file = self.adi_cron_file if self.is_adi else self.cron_file

					if not self.internal_variable.get("server_cron").get("custom_shutdown"):
						tmp_cron_content = self.internal_variable.get("cron_content").replace("&gt;&gt;",">>")
						cron_file.write_text(tmp_cron_content,encoding="utf-8")
						self.server_cron_custom_file.unlink(missing_ok=True)
						self.adi_cron_custom_file.unlink(missing_ok=True)
		
					else:
						cron_file = self.adi_cron_custom_file if self.is_adi else self.server_cron_custom_file
						self._create_cron_file(cron_file,True)
						self.cron_file.unlink(missing_ok=True)
						self.adi_cron_file.unlink(missing_ok=True)
				else:
					self._clean_cron_files(True,False,False)

			elif self.is_desktop and not self.is_client:
				cron_file = self.desktop_cron_file
				self._create_cron_file(cron_file,False)
				self._clean_cron_files(True,False,True)
	
		else:
			self._clean_cron_files(True,True,True)
			
		if self.is_server:
			self.build_thinclient_cron()
			
		return True
		
	#def check_server_shutdown

	def build_thinclient_cron(self):
		
		if self.internal_variable.get("cron_enabled") and self.internal_variable.get("cron_values").get("server_shutdown"):
			if not self.internal_variable.get("server_cron").get("custom_shutdown"):
				self.thinclient_cron_file.unlink(missing_ok=True)
				return True
	
		if self.internal_variable.get("cron_enabled"):
			cron_file = self.thinclient_cron_file
			self._create_cron_file(cron_file,False)
			return True
		
		self.thinclient_cron_file.unlink(missing_ok=True)
		
		return True

	#def build_thinclient_cron

	def _create_cron_file(self,cron_file,server=False):

		cron_command = "%s %s * * %s root %s >> /var/log/syslog\n"
		days = ""
		count = 1
		file_to_write = cron_file

		if server:
			shutdown_cmd = "/usr/sbin/shutdown-server-lliurex"
			minute = self.internal_variable.get("server_cron").get("cron_server_values").get("minute")
			hour = self.internal_variable.get("server_cron").get("cron_server_values").get("hour")
			days_list = self.internal_variable.get("server_cron").get("cron_server_values").get("weekdays")

		else:
			shutdown_cmd = "/usr/sbin/shutdown-lliurex"
			minute = self.internal_variable.get("cron_values").get("minute")
			hour = self.internal_variable.get("cron_values").get("hour")
			days_list = self.internal_variable.get("cron_values").get("weekdays")

		for day in days_list:
			if day:
				days += "%s,"%count
			count += 1
			
		days = days.rstrip(",")

		cron_content = cron_command%(minute,hour,days,shutdown_cmd)
		cron_content = cron_content.replace("&gt;&gt;",">>")

		file_to_write.write_text(cron_content, encoding="utf-8")
	
	#def _create_cron_file

	def _check_flavour(self):

		self.is_adi = False
		self.is_adi_client = False
		self.is_desktop = False
		self.is_client = False
		self.is_server = False

		try:
			result = subprocess.run(
				['lliurex-version', '-v'],
				stdout=subprocess.PIPE,
				stderr=subprocess.PIPE,
				text=True,
				check=True
			)

			flavours = [x.strip() for x in result.stdout.split(',') if x.strip()]


			if any('adi' in item or 'pro' in item for item in flavours):
				self.is_adi = True
				return

			if any('alu' in item for item in flavours):
				self.is_adi_client = True
				return

			if any('server' in item for item in flavours):
				self.is_server = True
				return

			if any('client' in item for item in flavours):
				self.is_client = True

			if any('desktop' in item for item in flavours):
				self.is_desktop = True

		except (subprocess.CalledProcessError, FileNotFoundError) as e:
			print(f"[ShutdownerManager]: Error checking LliureX version: {e}")
	
	#def _check_flavour
		
	def _check_connection_with_server(self):

		try:
			client = n4d.client.Client('https://server:9779',timeout=10)
			test = client.ShutdownerManager.is_cron_enabled()
			self.is_client = True
			return True
		except Exception as e:
			self.is_client = False
			return False

	#def _check_connection_with_server

#class ShutdownerManager
