# -*- coding: utf-8 -*-
from os import fsync, rename
from Components.config import config, ConfigSubsection, ConfigSelection, ConfigPIN, ConfigYesNo, ConfigSubList, ConfigInteger
from Components.ServiceList import refreshServiceList
from Screens.InputBox import PinInput
from Screens.MessageBox import MessageBox
from Tools.BoundFunction import boundFunction
from ServiceReference import ServiceReference
from Tools.Directories import resolveFilename, SCOPE_CONFIG
from Tools.Notifications import AddPopup, AddNotificationParentalControl, RemovePopup
from enigma import eTimer, eServiceCenter, iServiceInformation, eServiceReference, eDVBDB
from enigma import getDVBIMinimumAge
import time

TYPE_SERVICE = "SERVICE"
TYPE_BOUQUETSERVICE = "BOUQUETSERVICE"
TYPE_BOUQUET = "BOUQUET"
LIST_BLACKLIST = "blacklist"

FLAG_DONT_SHOW = 2  # Defined in lib/dvb/idvb.h as dxDontshow = 2 and dxIsParentalProtected = 256.
FLAG_IS_PARENTAL_PROTECTED = 256

FLAG_IS_PARENTAL_PROTECTED_HIDDEN = 256

config.ParentalControl = ConfigSubsection()
config.ParentalControl.storeservicepin = ConfigSelection(default="never", choices=[("never", _("Never"))] + [(str(x), ngettext("%d Minute", "%d Minutes", x) % x) for x in [5, 15, 30, 60]] + [("standby", _("Until standby/restart"))])
config.ParentalControl.configured = ConfigYesNo(default=False)
config.ParentalControl.setuppinactive = ConfigYesNo(default=False)
config.ParentalControl.retries = ConfigSubsection()
config.ParentalControl.retries.servicepin = ConfigSubsection()
config.ParentalControl.retries.servicepin.tries = ConfigInteger(default=3)
config.ParentalControl.retries.servicepin.time = ConfigInteger(default=3)
config.ParentalControl.servicepin = ConfigSubList()
config.ParentalControl.servicepin.append(ConfigPIN(default=0))
config.ParentalControl.age = ConfigSelection(default="18", choices=[("0", _("No age block"))] + list((str(x), "%d+" % x) for x in range(3, 19)))
config.ParentalControl.hideBlacklist = ConfigYesNo(default=False)
config.ParentalControl.serviceFlagsMigrated = ConfigYesNo(default=False)
config.ParentalControl.config_sections = ConfigSubsection()
config.ParentalControl.config_sections.main_menu = ConfigYesNo(default=False)
config.ParentalControl.config_sections.configuration = ConfigYesNo(default=False)
config.ParentalControl.config_sections.timer_menu = ConfigYesNo(default=False)
config.ParentalControl.config_sections.plugin_browser = ConfigYesNo(default=False)
config.ParentalControl.config_sections.standby_menu = ConfigYesNo(default=False)
config.ParentalControl.config_sections.software_update = ConfigYesNo(default=False)
config.ParentalControl.config_sections.manufacturer_reset = ConfigYesNo(default=True)
config.ParentalControl.config_sections.movie_list = ConfigYesNo(default=False)
config.ParentalControl.config_sections.context_menus = ConfigYesNo(default=False)
config.ParentalControl.config_sections.multiboot = ConfigYesNo(default=False)
config.ParentalControl.config_sections.flash_restore = ConfigYesNo(default=False)
config.ParentalControl.config_sections.storage = ConfigYesNo(default=False)
config.ParentalControl.config_sections.packages = ConfigYesNo(default=False)
config.ParentalControl.config_sections.extensions_menu = ConfigYesNo(default=False)

#Added for backwards compatibility with some 3rd party plugins that depend on this config
config.ParentalControl.servicepinactive = config.ParentalControl.configured
config.ParentalControl.setuppin = config.ParentalControl.servicepin[0]
config.ParentalControl.retries.setuppin = config.ParentalControl.retries.servicepin
config.ParentalControl.type = ConfigSelection(default="blacklist", choices=[(LIST_BLACKLIST, _("blacklist"))])


class ParentalControl:
	def __init__(self):
		self.filesOpened = False
		self.PinDlg = None
		self.sessionPinTimer = eTimer()
		self.sessionPinTimer.callback.append(self.resetSessionPin)
		self.getConfigValues()

	def serviceMethodWrapper(self, service, method, *args):
		if TYPE_BOUQUET in service:
			method(service, TYPE_BOUQUET, *args)
			visited = {service}  # Bouquets can contain each other.
			bouquets = [service]
			while bouquets:
				for ref in self.readServicesFromBouquet(bouquets.pop(), "C"):
					sRef = str(ref[0])
					if sRef in visited:
						continue
					method(sRef, TYPE_BOUQUETSERVICE, *args)
					if "FROM BOUQUET" in sRef:
						visited.add(sRef)
						bouquets.append(sRef)
		else:
			ref = ServiceReference(service)
			sRef = str(ref)
			method(sRef, TYPE_SERVICE, *args)

	def isProtected(self, ref):
		if not config.ParentalControl.servicepin[0].value or not config.ParentalControl.servicepinactive.value or not ref:
			return False
		if self.storeServicePin != config.ParentalControl.storeservicepin.value:
			self.getConfigValues()
		service = ref.toCompareString()
		path = ref.getPath()
		info = eServiceCenter.getInstance().info(ref)
		age = 0
		if path.startswith("/"):
			if service.startswith("1:"):
				refstr = info and info.getInfoString(ref, iServiceInformation.sServiceref)
				service = refstr and eServiceReference(refstr).toCompareString()
			if [x for x in path[1:].split("/") if x.startswith(".") and not x == ".Trash"]:
				age = 18
		elif int(config.ParentalControl.age.value):
			event = info and info.getEvent(ref)
			rating = event and event.getParentalData()
			age = rating and rating.getRating()
			age = age and age <= 15 and age + 3 or 0
			age = max(age, getDVBIMinimumAge(ref))
		return (age and age >= int(config.ParentalControl.age.value)) or service and service in self.blacklist

	# For a group (alternatives), groupService is the service that is going to be played. It is checked as well.
	#
	def isServicePlayable(self, ref, callback, session=None, groupService=None):  # Without a callback the PIN is not asked.
		if self.isProtected(ref):
			if self.sessionPinCached:
				return True
			if callback is None:
				return False
			self.session = session
			self.callback = callback
			service = ref.toCompareString()
			title = ("FROM BOUQUET \"userbouquet." in service or "FROM BOUQUET \"subbouquet." in service) and _("This bouquet is protected by a parental control PIN!") or _("This service is protected by a parental control PIN!")
			if session:
				RemovePopup("Parental control")
				if self.PinDlg:
					self.PinDlg.close()
				self.PinDlg = session.openWithCallback(boundFunction(self.servicePinEntered, ref), PinInput, triesEntry=config.ParentalControl.retries.servicepin, pinList=self.getPinList(), service=ServiceReference(ref).getServiceName(), title=title, windowTitle=_("Parental control"), simple=False, zap=True)
			else:
				AddNotificationParentalControl(boundFunction(self.servicePinEntered, ref), PinInput, triesEntry=config.ParentalControl.retries.servicepin, pinList=self.getPinList(), service=ServiceReference(ref).getServiceName(), title=title, windowTitle=_("Parental control"), zap=True)
			return False
		elif groupService and ref.flags & eServiceReference.isGroup:  # The callback still gets the group.
			return self.isServicePlayable(groupService, lambda ref, group=ref, **options: callback(ref=group, **options), session)
		else:
			return True

	def protectService(self, service):
		if service not in self.blacklist:
			self.serviceMethodWrapper(service, self.addServiceToList, self.blacklist)
			self.hideBlacklist(refresh=False)  # The context menu reloads the current list.

	def unProtectService(self, service):
		if service in self.blacklist:
			oldBlacklist = self.blacklist.copy()
			self.serviceMethodWrapper(service, self.removeServiceFromList, self.blacklist)
			self.updateBlacklist(release=True)  # The PIN was entered. A service can be in more than one protected bouquet.
			for oldService, types in oldBlacklist.items():
				self.unhideService(oldService, types)
			refreshServiceList()

	def unhideService(self, service, type):  # A service that is no longer protected must not stay hidden by hideBlacklist.
		if TYPE_BOUQUET not in service and service not in self.blacklist:
			eDVBDB.getInstance().removeFlag(eServiceReference(service), FLAG_IS_PARENTAL_PROTECTED)

	# Read the services of the protected bouquets again. Services are only released on request,
	# because the PIN is not needed to delete a protected bouquet or to remove services from it.
	#
	def updateBlacklist(self, release=False):
		blacklist = {} if release else self.blacklist
		for service, types in list(self.blacklist.items()):
			if TYPE_SERVICE in types or TYPE_BOUQUET in types:
				self.serviceMethodWrapper(service, self.addServiceToList, blacklist)
		self.blacklist = blacklist

	# Services that were added to a protected bouquet are protected at once. Reading large bouquets
	# takes some time, so nothing is done if the edited bouquet is not protected. As long as the
	# files are not opened there is nothing to do, the bouquets are read when the list is needed.
	#
	def bouquetsEdited(self, bouquet=None):
		if self.filesOpened and (bouquet is None or self.isBouquetProtected(bouquet)):
			self.updateBlacklist()
			self.hideBlacklist(refresh=False)

	def isBouquetProtected(self, bouquet):
		name = bouquet.toCompareString().split("FROM BOUQUET")[-1]  # In single bouquet mode there is a filter in front of it.
		return any(service.endswith(name) for service in self.blacklist)

	def getProtectionLevel(self, service):
		return service not in self.blacklist and -1 or 0

	def isServiceProtectionBouquet(self, service):
		return service in self.blacklist and TYPE_BOUQUETSERVICE in self.blacklist[service]

	def getConfigValues(self):
		self.checkPinInterval = False
		self.checkPinIntervalCancel = False
		self.checkSessionPin = False

		self.sessionPinCached = False
		self.pinIntervalSeconds = 0
		self.pinIntervalSecondsCancel = 0

		self.storeServicePin = config.ParentalControl.storeservicepin.value

		if self.storeServicePin == "standby":
			self.checkSessionPin = True
		elif self.storeServicePin != "never":
			self.checkPinInterval = True
			iMinutes = float(self.storeServicePin)
			iSeconds = int(iMinutes * 60)
			self.pinIntervalSeconds = iSeconds

	def standbyCounterCallback(self, configElement):
		self.resetSessionPin()

	def resetSessionPin(self):
		self.updateBlacklist(release=self.sessionPinCached)  # The bouquets can also be edited by other tools, for example by the web interface.
		self.sessionPinCached = False
		self.hideBlacklist()
		refreshServiceList()

	def getCurrentTimeStamp(self):
		return time.time()

	def getPinList(self):
		return [x.value for x in config.ParentalControl.servicepin]

	def setSessionPinCached(self):
		if self.checkSessionPin:
			self.sessionPinCached = True
		if self.checkPinInterval:
			self.sessionPinCached = True
			self.sessionPinTimer.startLongTimer(self.pinIntervalSeconds)

	def servicePinEntered(self, service, result=None):
		if result in ("zapup", "zapdown"):
			from Screens.InfoBar import InfoBar
			InfoBarInstance = InfoBar.instance
			if InfoBarInstance and hasattr(InfoBarInstance, "servicelist"):
				InfoBarInstance.servicelist.servicelist.setCurrent(service)
				if result == "zapdown":
					InfoBarInstance.servicelist.servicelist.moveDown()

				else:
					InfoBarInstance.servicelist.servicelist.moveUp()
				InfoBarInstance.servicelist.zap()
		elif result:
			self.setSessionPinCached()
			self.hideBlacklist()
			self.callback(ref=service, forceRestart=True)
		elif result == False:
			messageText = _("The PIN code you entered is wrong.")
			if self.session:
				self.session.open(MessageBox, messageText, MessageBox.TYPE_INFO, timeout=5)
			else:
				AddPopup(messageText, MessageBox.TYPE_ERROR, timeout=5)

	def saveListToFile(self, sWhichList, vList):
		lines = []
		for sService, sType in vList.items():
			# Only Services that are selected directly and bouquets are saved. Services that are added by a
			# bouquet are not saved. This is the reason for the change in self.whitelist and self.blacklist.
			if TYPE_SERVICE in sType or TYPE_BOUQUET in sType:
				lines.append(str(sService))
		if lines:
			lines.append("")
		filename = resolveFilename(SCOPE_CONFIG, sWhichList)
		try:  # The old list is only replaced after the new one was written completely.
			with open(f"{filename}.writing", "w", encoding="UTF-8") as fd:
				fd.write("\n".join(lines))
				fd.flush()
				fsync(fd.fileno())
			rename(f"{filename}.writing", filename)
		except OSError as err:
			print(f"[{MODULE_NAME}] Error {err.errno}: Unable to write '{filename}'!  ({err.strerror})")
			return False
		return True

	def openListFromFile(self, sWhichList):
		result = {}
		try:
			for x in open(resolveFilename(SCOPE_CONFIG, sWhichList), 'r'):
				sPlain = x.strip()
				self.serviceMethodWrapper(sPlain, self.addServiceToList, result)
		except:
			pass
		return result

	def addServiceToList(self, service, type, vList):
		if service in vList:
			if not type in vList[service]:
				vList[service].append(type)
		else:
			vList[service] = [type]

	def removeServiceFromList(self, service, type, vList):
		if service in vList:
			if type in vList[service]:
				vList[service].remove(type)
			if not vList[service]:
				del vList[service]

	def readServicesFromBouquet(self, sBouquetSelection, formatstring):
		serviceHandler = eServiceCenter.getInstance()
		refstr = sBouquetSelection
		root = eServiceReference(refstr)
		path = root.getPath()
		bouquetStart = path.find("FROM BOUQUET")
		if bouquetStart >= 0:  # A bouquet query skips hidden services unless a filter rejects them, and "bouquet" never matches, so all members are returned. This also replaces a service type filter.
			root.setPath(f"(bouquet == all) {path[bouquetStart:]}")
		list = serviceHandler and serviceHandler.list(root)
		if list:
			services = list.getContent("CN", True)
			return services
		return []

	# Read the services of the protected bouquets again after a bouquet was moved. Only movedServices can lose their
	# inherited protection. Other services can still be protected although no protected bouquet contains them any more,
	# because the PIN is not needed to remove a service from a bouquet. This does not use the blacklist file, so the
	# protection can't get lost if the file can't be written or read.
	#
	def rebuildBlacklist(self, movedServices):
		movedServices = [x for x in movedServices if TYPE_BOUQUETSERVICE in self.blacklist.get(x, [])]
		for service in movedServices:
			self.removeServiceFromList(service, TYPE_BOUQUETSERVICE, self.blacklist)
		for bouquet in [ref for ref, types in self.blacklist.items() if TYPE_BOUQUET in types]:
			self.serviceMethodWrapper(bouquet, self.addServiceToList, self.blacklist)
		for service in movedServices:
			self.unhideService(service, TYPE_BOUQUETSERVICE)
		self.hideBlacklist()

	def save(self):
		return self.saveListToFile(LIST_BLACKLIST, self.blacklist) if self.filesOpened else True

	def open(self, save=False):
		oldBlacklist = self.blacklist if self.filesOpened else {}
		if save:
			self.save()
		self.blacklist = self.openListFromFile(LIST_BLACKLIST)
		if not self.filesOpened and not config.ParentalControl.serviceFlagsMigrated.value:
			self.migrateServiceFlags()
		for service, types in oldBlacklist.items():
			self.unhideService(service, types)
		self.hideBlacklist()
		if oldBlacklist and not self.blacklist:  # Without protected services hideBlacklist does not refresh the service list.
			refreshServiceList()
		if not self.filesOpened:
			config.misc.standbyCounter.addNotifier(self.standbyCounterCallback, initial_call=False)
			self.filesOpened = True
		refreshServiceList()

	def __getattr__(self, name):
		if name in ('blacklist', 'whitelist'):
			if not self.filesOpened:
				self.open()
				return getattr(self, name)
		raise AttributeError(name)

	# Older versions used FLAG_DONT_SHOW to hide the protected services and the direct members of the protected
	# bouquets. It is saved in the lamedb, so these services would stay hidden when the PIN was entered. This is
	# only done once, and only with the settings that hide the services at startup. With other settings the older
	# versions removed the flag again, so it belongs to a service that was hidden for another reason.
	#
	def migrateServiceFlags(self):
		settings = config.ParentalControl
		if settings.servicepinactive.value and settings.storeservicepin.value != "never" and settings.hideBlacklist.value:
			services = set()
			for service, types in self.blacklist.items():
				if TYPE_SERVICE in types:
					services.add(service)
				elif TYPE_BOUQUET in types:
					services.update(ref[0] for ref in self.readServicesFromBouquet(service, "C"))
			database = eDVBDB.getInstance()
			hidden = [ref for ref in map(eServiceReference, services) if database.getFlag(ref) & FLAG_DONT_SHOW]
			for service in hidden:
				database.removeFlag(service, FLAG_DONT_SHOW)
			if hidden and database.flush() != 0:
				for service in hidden:
					database.addFlag(service, FLAG_DONT_SHOW)
				print(f"[{MODULE_NAME}] Unable to save the migrated service flags. This is tried again at the next start.")
				return
		settings.serviceFlagsMigrated.value = True
		settings.serviceFlagsMigrated.save()

	# FLAG_IS_PARENTAL_PROTECTED is not saved in the lamedb, so a service that is no longer protected can not
	# stay hidden after a restart. FLAG_DONT_SHOW is not changed, it belongs to services that are hidden for
	# another reason.
	#
	def hideBlacklist(self, refresh=True):
		if self.blacklist:
			if config.ParentalControl.servicepinactive.value and config.ParentalControl.storeservicepin.value != "never" and config.ParentalControl.hideBlacklist.value and not self.sessionPinCached:
				for ref in self.blacklist:
					if TYPE_BOUQUET not in ref:
						eDVBDB.getInstance().addFlag(eServiceReference(ref), FLAG_IS_PARENTAL_PROTECTED)
			else:
				for ref in self.blacklist:
					if TYPE_BOUQUET not in ref:
						eDVBDB.getInstance().removeFlag(eServiceReference(ref), FLAG_IS_PARENTAL_PROTECTED)
			if refresh:
				refreshServiceList()

	def setHideFlag(self, ref, flag):
		if TYPE_BOUQUET in ref:
			if "alternatives" in ref or TYPE_BOUQUETSERVICE in self.blacklist[ref]:
				return
			ref = ref.split(":")
			ref[1], ref[9] = '519', '1'
			ref_remove = eServiceReference(":".join(ref))
			ref[1], ref[9] = '7', '0'
			ref_add = eServiceReference(":".join(ref))
			if flag:
				ref_remove, ref_add = ref_add, ref_remove
			list = eServiceCenter.getInstance().list(eServiceReference('1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "bouquets.%s" ORDER BY bouquet' % ('tv' if ref[2] == '1' else 'radio')))
			if list:
				mutableList = list.startEdit()
				if not mutableList.addService(ref_add, ref_remove):
					mutableList.removeService(ref_remove, False)
		else:
			if flag:
				eDVBDB.getInstance().addFlag(eServiceReference(ref), FLAG_IS_PARENTAL_PROTECTED_HIDDEN)
			else:
				eDVBDB.getInstance().removeFlag(eServiceReference(ref), FLAG_IS_PARENTAL_PROTECTED_HIDDEN)


parentalControl = ParentalControl()
