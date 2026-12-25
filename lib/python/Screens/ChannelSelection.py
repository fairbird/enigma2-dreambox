# -*- coding: utf-8 -*-
import os
from os import listdir, remove, rename, replace, stat
from os.path import isfile, join
from re import search
from time import time, localtime, strftime
from weakref import ref as weakrefRef
from Screens.Screen import Screen
from Screens.Setup import Setup
import Screens.InfoBar
from Components.ParentalControl import TYPE_BOUQUET, TYPE_BOUQUETSERVICE, parentalControl
from Components.Button import Button
from Components.Label import Label
from Components.Sources.Boolean import Boolean
from Components.Pixmap import Pixmap
from Components.ServiceList import ServiceList, ServiceListLegacy, refreshServiceList
from Components.ActionMap import NumberActionMap, ActionMap, HelpableActionMap, HelpableNumberActionMap
from Components.MenuList import MenuList
from Components.ServiceEventTracker import InfoBarBase, ServiceEventTracker
from skin import EMERGENCY_SKIN, findSkinScreen, getSkinFactor
from ServiceReference import ServiceReference, getStreamRelayRef, isRadioServiceReference, serviceRefAppendPath, service_types_radio_ref, service_types_tv_ref
from enigma import eServiceReference, eServiceReferenceDVB, eEPGCache, eServiceCenter, eRCInput, eTimer, eWindow, eDVBDB, iPlayableService, iServiceInformation, getPrevAsciiCode, loadPNG, eProfileWrite
eProfileWrite("ChannelSelection.py 1")
from Screens.EpgSelection import EPGSelection
from Components.config import config, configfile, ConfigSubsection, ConfigText, ConfigYesNo, ConfigSelection, ConfigText
from Tools.NumericalTextInput import NumericalTextInput
eProfileWrite("ChannelSelection.py 2")
from Components.NimManager import nimmanager
eProfileWrite("ChannelSelection.py 2.1")
from Components.Sources.RdsDecoder import RdsDecoder
eProfileWrite("ChannelSelection.py 2.2")
from Components.Sources.ServiceEvent import ServiceEvent
from Components.Sources.Event import Event
eProfileWrite("ChannelSelection.py 2.3")
from Components.Input import Input
eProfileWrite("ChannelSelection.py 3")
from Components.ChoiceList import ChoiceList, ChoiceEntryComponent
from Components.SystemInfo import BoxInfo
from Components.Sources.StaticText import StaticText
from Screens.InputBox import PinInput
from Screens.VirtualKeyBoard import VirtualKeyBoard
from Screens.MessageBox import MessageBox
from Screens.ServiceInfo import ServiceInfo
from Screens.Hotkey import InfoBarHotkey, hotkeyActionMap, hotkey
eProfileWrite("ChannelSelection.py 4")
from Screens.PictureInPicture import PictureInPicture
from Screens.RdsDisplay import RassInteractive
from Tools.BoundFunction import boundFunction
from Tools.Directories import scopeConfig
from Tools.Notifications import RemovePopup
from Tools.Alternatives import GetWithAlternative, CompareWithAlternatives
from Tools.Directories import fileExists, resolveFilename, sanitizeFilename, SCOPE_PLUGINS
from Plugins.Plugin import PluginDescriptor
from Components.PluginComponent import plugins
from Screens.ChoiceBox import ChoiceBox
from Screens.EventView import EventViewEPGSelect
from Components.Sources.List import List
from Components.Sources.StaticText import StaticText
from Components.Renderer.Picon import getChannelSelectionPiconName
eProfileWrite("ChannelSelection.py after imports")

FLAG_SERVICE_NEW_FOUND = 64
FLAG_IS_DEDICATED_3D = 128
FLAG_CENTER_DVB_SUBS = 2048  # define in lib/dvb/idvb.h as dxNewFound = 64 and dxIsDedicated3D = 128
FLAG_NO_AI_TRANSLATION = 8192


class InsertService(Setup):
	def __init__(self, session):
		self.createConfig()
		Setup.__init__(self, session, None)

	def createConfig(self):
		choices = [("Select Service", _("Select Service"))]
		if BoxInfo.getItem("HasHDMIin"):
			choices.append(("HDMI-in", _("HDMI-In")))
		choices.append(("IPTV stream", _("Enter URL")))
		self.servicetype = ConfigSelection(choices=choices)
		self.streamtype = ConfigSelection(["1", "4097", "5001", "5002"])
		self.streamurl = ConfigText("http://some_url_to_stream")
		self.servicename = ConfigText("default_name")

	def createSetup(self):
		if self.servicetype.value == "HDMI-in":
			self.servicerefstring = '8192:0:1:0:0:0:0:0:0:0::%s' % self.servicename.value
		else:
			self.servicerefstring = '%s:0:1:0:0:0:0:0:0:0:%s:%s' % (self.streamtype.value, self.streamurl.value.replace(':', '%3a'), self.servicename.value)
		self.title = '%s [%s]' % (_("Insert Service"), self.servicerefstring)
		self.list = []
		self.list.append((_("Service Type"), self.servicetype, _("Select service type")))
		if self.servicetype.value != "Select Service":
			if self.servicetype.value != "HDMI-in":
				self.list.append((_("Stream Type"), self.streamtype, _("Select stream type")))
				self.list.append((_("Stream URL"), self.streamurl, _("Select stream URL")))
			self.list.append((_("Service Name"), self.servicename, _("Select service name")))
		self["config"].list = self.list

	def changedEntry(self):
		self.createSetup()

	def keySave(self):
		if self.servicetype.value == "Select Service":
			self.session.openWithCallback(self.channelSelectionCallback, SimpleChannelSelection, _("Select channel"))
		else:
			self.close(eServiceReference(self.servicerefstring))

	def keySelect(self):
		self.keySave()

	def channelSelectionCallback(self, *args):
		if len(args):
			self.close(args[0])


class BouquetSelector(Screen):
	def __init__(self, session, bouquets, selectedFunc, enableWrapAround=True):
		Screen.__init__(self, session)
		self.setTitle(_("Choose bouquet"))

		self.selectedFunc = selectedFunc

		self["actions"] = ActionMap(["OkCancelActions"],
			{
				"ok": self.okbuttonClick,
				"cancel": self.cancelClick
			})
		entrys = [(x[0], x[1]) for x in bouquets]
		self["menu"] = MenuList(entrys, enableWrapAround)

	def getCurrent(self):
		cur = self["menu"].getCurrent()
		return cur and cur[1]

	def okbuttonClick(self):
		self.selectedFunc(self.getCurrent())

	def up(self):
		self["menu"].up()

	def down(self):
		self["menu"].down()

	def cancelClick(self):
		self.close(False)


class SilentBouquetSelector:
	def __init__(self, bouquets, enableWrapAround=False, current=0):
		self.bouquets = [b[1] for b in bouquets]
		self.pos = current
		self.count = len(bouquets)
		self.enableWrapAround = enableWrapAround

	def up(self):
		if self.pos > 0 or self.enableWrapAround:
			self.pos = (self.pos - 1) % self.count

	def down(self):
		if self.pos < (self.count - 1) or self.enableWrapAround:
			self.pos = (self.pos + 1) % self.count

	def getCurrent(self):
		return self.bouquets[self.pos]


# csel.bouquet_mark_edit values
OFF = 0
EDIT_BOUQUET = 1
EDIT_ALTERNATIVES = 2


def append_when_current_valid(current, menu, args, level=0, key="dummy"):
	if current and current.valid() and level <= config.usage.setup_level.index:
		menu.append(ChoiceEntryComponent(key, args))


def removed_userbouquets_available():
	for file in os.listdir("/etc/enigma2/"):
		if file.startswith("userbouquet") and file.endswith(".del"):
			return True
	return False


class ChannelContextMenu(Screen):
	def __init__(self, session, csel):

		Screen.__init__(self, session, enableHelp=True)
		self.setTitle(_("Channel context menu"))
		self.csel = csel
		self.bsel = None
		if self.isProtected():
			self.onFirstExecBegin.append(boundFunction(self.session.openWithCallback, self.protectResult, PinInput, pinList=[x.value for x in config.ParentalControl.servicepin], triesEntry=config.ParentalControl.retries.servicepin, title=_("Please enter the correct PIN code"), windowTitle=_("Enter PIN code")))

		self["actions"] = ActionMap(["OkCancelActions", "ColorActions", "NumberActions", "MenuActions"],
			{
				"ok": self.okbuttonClick,
				"cancel": self.cancelClick,
				"blue": self.showServiceInPiP,
				"red": self.playMain,
				"menu": self.openSetup,
				"1": self.unhideParentalServices,
				"2": self.renameEntry,
				"3": self.findCurrentlyPlayed,
				"4": self.showSubservices,
				"5": self.insertEntry,
				"6": self.addServiceToBouquetOrAlternative,
				"7": self.toggleMoveModeSelect,
				"8": self.removeEntry,
				"9": self.startOrMoveSelection,
				"0": self.copySelectionShortcut
			})
		menu = []

		self.removeFunction = False
		self.addFunction = False
		self.bouquetInputFunction = self.showBouquetInputBox  # Inside a bouquet the key 1 adds a sub-bouquet.
		self.PiPAvailable = False
		current = csel.getCurrentSelection()
		current_root = csel.getRoot()
		current_sel_path = current.getPath()
		current_sel_flags = current.flags
		self.inBouquetRootList = current_root and 'FROM BOUQUET "bouquets.' in current_root.getPath()  # FIXME HACK
		inAlternativeList = current_root and 'FROM BOUQUET "alternatives' in current_root.getPath()
		self.inBouquet = csel.getMutableList() is not None
		haveBouquets = config.usage.multibouquet.value
		self.subservices = csel.getSubservices(current)
		from Components.ParentalControl import parentalControl
		self.parentalControl = parentalControl
		self.parentalControlEnabled = config.ParentalControl.servicepin[0].value and config.ParentalControl.servicepinactive.value

		if csel.channelMoveSelectMode:
			# skip all normal/plugin menu building entirely while in multi-select mode,
			# so no plugin (e.g. WHERE_CHANNEL_CONTEXT_MENU entries) can inject itself here
			self.removeFunction = self.removeCurrentService
			if self.inBouquet:
				append_when_current_valid(current, menu, (_("Move selection to bouquet"), self.moveChannelsToBouquetSelected), level=0, key="9")
			append_when_current_valid(current, menu, (_("Copy selection to bouquet"), self.copyChannelsToBouquetSelected), level=0, key="0")
			removeLabel = _("Remove selection from bouquet") if self.inBouquet else _("Remove selected services")
			append_when_current_valid(current, menu, (removeLabel, self.removeEntry), level=0, key="8")
			append_when_current_valid(current, menu, (_("Cancel selection"), self.cancelChannelMoveSelect), level=0, key="7")
			self["menu"] = ChoiceList(menu)
			# some plugins (e.g. TMBD) monkey-patch this whole __init__ and insert their
			# own entry into self["menu"].list right after it returns; keep an independent
			# copy (not the same list object) and re-force it once actually shown
			self.restrictedMultiSelectMenu = list(menu)
			self.onShown.append(self.enforceMultiSelectMenu)
			return

		if not (current_sel_path or current_sel_flags & (eServiceReference.isDirectory | eServiceReference.isMarker)) or current_sel_flags & eServiceReference.isGroup:
			append_when_current_valid(current, menu, (_("Show transponder info"), self.showServiceInformations), level=2)
		if self.subservices and not csel.isSubservices():
			append_when_current_valid(current, menu, (_("Show Subservices Of Active Service"), self.showSubservices), key="4")
		if csel.bouquet_mark_edit == OFF and not csel.entry_marked:
			if not self.inBouquetRootList:
				isPlayable = not (current_sel_flags & (eServiceReference.isMarker | eServiceReference.isDirectory))
				if isPlayable:
					for plugin in plugins.getPlugins(PluginDescriptor.WHERE_CHANNEL_CONTEXT_MENU):
						if plugin.serviceFilter is None or plugin.serviceFilter(current):
							append_when_current_valid(current, menu, (plugin.name, boundFunction(self.runPlugin, plugin)), key="bullet")
					if config.servicelist.startupservice.value == current.toString():
						append_when_current_valid(current, menu, (_("Stop using as startup service"), self.unsetStartupService), level=0)
					else:
						append_when_current_valid(current, menu, (_("Set as startup service"), self.setStartupService), level=0)
					if self.parentalControlEnabled:
						if self.parentalControl.getProtectionLevel(current.toCompareString()) == -1:
							append_when_current_valid(current, menu, (_("Add to parental protection"), boundFunction(self.addParentalProtection, current)), level=0)
						else:
							if self.parentalControl.isServiceProtectionBouquet(current.toCompareString()):
								append_when_current_valid(current, menu, (_("Service belongs to a parental protected bouquet"), self.cancelClick), level=0)
							else:
								append_when_current_valid(current, menu, (_("Remove from parental protection"), boundFunction(self.removeParentalProtection, current)), level=0)
						if self.parentalControl.blacklist and config.ParentalControl.hideBlacklist.value and not self.parentalControl.sessionPinCached and config.ParentalControl.storeservicepin.value != "never":
							append_when_current_valid(current, menu, (_("Unhide parental control services"), self.unhideParentalServices), level=0, key="1")
					if BoxInfo.getItem("3DMode") and fileExists(resolveFilename(SCOPE_PLUGINS, "SystemPlugins/OSD3DSetup/plugin.pyc")):
						if eDVBDB.getInstance().getFlag(eServiceReference(current.toString())) & FLAG_IS_DEDICATED_3D:
							append_when_current_valid(current, menu, (_("Unmark service as dedicated 3D service"), self.removeDedicated3DFlag), level=2)
						else:
							append_when_current_valid(current, menu, (_("Mark service as dedicated 3D service"), self.addDedicated3DFlag), level=2)
					if not (current_sel_path):
						if Screens.InfoBar.InfoBar.instance.checkHideVBI(current):
							append_when_current_valid(current, menu, (_("Uncover dashed flickering line for this service"), self.toggleVBI), level=1)
						else:
							append_when_current_valid(current, menu, (_("Cover dashed flickering line for this service"), self.toggleVBI), level=1)
						if BoxInfo.getItem("HAVEINITCAM"):
							if Screens.InfoBar.InfoBar.instance.checkStreamrelay(current):
								append_when_current_valid(current, menu, (_("Play service without Stream Relay"), self.toggleStreamrelay), level=1)
							else:
								append_when_current_valid(current, menu, (_("Play service with Stream Relay"), self.toggleStreamrelay), level=1)
						if eDVBDB.getInstance().getCachedPid(eServiceReference(current.toString()), 9) >> 16 not in (-1, eDVBDB.getInstance().getCachedPid(eServiceReference(current.toString()), 2)):
							#Only show when a DVB subtitle is cached on this service
							if eDVBDB.getInstance().getFlag(eServiceReference(current.toString())) & FLAG_CENTER_DVB_SUBS:
								append_when_current_valid(current, menu, (_("Do not center DVB subs on this service"), self.removeCenterDVBSubsFlag), level=2)
							else:
								append_when_current_valid(current, menu, (_("Do center DVB subs on this service"), self.addCenterDVBSubsFlag), level=2)
					if BoxInfo.getItem("AISubs"):
						if eDVBDB.getInstance().getFlag(eServiceReference(current.toString())) & FLAG_NO_AI_TRANSLATION:
							append_when_current_valid(current, menu, (_("Translate Subs On This Service"), self.removeNoAITranslationFlag))
						else:
							append_when_current_valid(current, menu, (_("Don't Translate Subs On This Service"), self.addNoAITranslationFlag))
					if not csel.isSubservices():
						if haveBouquets:
							bouquets = self.csel.getBouquetList()
							if bouquets is not None and len(bouquets) == 1:  # Only read all bouquets if the sub-bouquets matter.
								bouquets = self.csel.getBouquetList(recursive=True)
							if bouquets is None:
								bouquetCnt = 0
							else:
								bouquetCnt = len(bouquets)
							if not csel.movemode and (not self.inBouquet or bouquetCnt > 1):
								append_when_current_valid(current, menu, (_("Add service to bouquet"), self.addServiceToBouquetSelected), level=0, key="5")
								self.addFunction = self.addServiceToBouquetSelected
							if not self.inBouquet:
								append_when_current_valid(current, menu, (_("Remove entry"), self.removeEntry), level=0, key="8")
								self.removeFunction = self.removeSatelliteService
						else:
							if not self.inBouquet:
								append_when_current_valid(current, menu, (_("Add service to favourites"), self.addServiceToBouquetSelected), level=0, key="5")
								self.addFunction = self.addServiceToBouquetSelected
					if BoxInfo.getItem("PIPAvailable"):
						self.PiPAvailable = True
						if self.csel.dopipzap:
							append_when_current_valid(current, menu, (_("Play in main window"), self.playMain), level=0, key="red")
						else:
							append_when_current_valid(current, menu, (_("Play as Picture in Picture"), self.showServiceInPiP), level=0, key="blue")
					if not self.inBouquet and not csel.isSubservices():
						append_when_current_valid(current, menu, (_("Enable multi selection"), self.startChannelMoveSelect), level=0, key="9")
					append_when_current_valid(current, menu, (_("Find currently playing service"), self.findCurrentlyPlayed), level=0, key="3")
				else:
					if 'FROM SATELLITES' in current_root.getPath() and current and _("Services") in eServiceCenter.getInstance().info(current).getName(current):
						unsigned_orbpos = current.getUnsignedData(4) >> 16
						if unsigned_orbpos == 0xFFFF:
							append_when_current_valid(current, menu, (_("Remove cable services"), self.removeSatelliteServices), level=0)
						elif unsigned_orbpos == 0xEEEE:
							append_when_current_valid(current, menu, (_("Remove terrestrial services"), self.removeSatelliteServices), level=0)
						else:
							append_when_current_valid(current, menu, (_("Remove selected satellite"), self.removeSatelliteServices), level=0)
					if haveBouquets:
						if not self.inBouquet and "PROVIDERS" not in current_sel_path:
							append_when_current_valid(current, menu, (_("Copy To Bouquet"), self.copyCurrentToBouquetList))
							if BoxInfo.getItem("HAVEINITCAM"):
								append_when_current_valid(current, menu, (_("Copy to bouquets"), self.copyCurrentToBouquetList), level=0)
					if ("flags == %d" % (FLAG_SERVICE_NEW_FOUND)) in current_sel_path:
						append_when_current_valid(current, menu, (_("Remove all new found flags"), self.removeAllNewFoundFlags), level=0)
				if self.inBouquet:
					append_when_current_valid(current, menu, (_("Rename entry"), self.renameEntry), level=0, key="2")
					if not inAlternativeList:
						append_when_current_valid(current, menu, (_("Remove entry"), self.removeEntry), level=0, key="8")
						self.removeFunction = self.removeCurrentService
						if config.usage.setup_level.index >= 2:
							menu.append(ChoiceEntryComponent("4", (_("Insert entry"), self.insertService)))
				if current_root and ("flags == %d" % (FLAG_SERVICE_NEW_FOUND)) in current_root.getPath():
					append_when_current_valid(current, menu, (_("Remove new found flag"), self.removeNewFoundFlag), level=0)
			else:
				if self.parentalControlEnabled:
					if self.parentalControl.blacklist and config.ParentalControl.hideBlacklist.value and not self.parentalControl.sessionPinCached and config.ParentalControl.storeservicepin.value != "never":
						append_when_current_valid(current, menu, (_("Unhide parental control services"), self.unhideParentalServices), level=0, key="1")
					if self.parentalControl.getProtectionLevel(current.toCompareString()) == -1:
						append_when_current_valid(current, menu, (_("Add bouquet to parental protection"), boundFunction(self.addParentalProtection, current)), level=0)
					else:
						append_when_current_valid(current, menu, (_("Remove bouquet from parental protection"), boundFunction(self.removeParentalProtection, current)), level=0)
				menu.append(ChoiceEntryComponent("4", (_("Add bouquet"), self.keyAddBouquet)))
				append_when_current_valid(current, menu, (_("Rename entry"), self.renameEntry), level=0, key="2")
				append_when_current_valid(current, menu, (_("Remove entry"), self.removeEntry), level=0, key="8")
				self.removeFunction = self.removeBouquet
				if removed_userbouquets_available():
					append_when_current_valid(current, menu, (_("Purge deleted user bouquets"), self.purgeDeletedBouquets), level=0)
					append_when_current_valid(current, menu, (_("Restore deleted user bouquets"), self.restoreDeletedBouquets), level=0)
				if Screens.InfoBar.InfoBar.instance.checkBouquets(current.toString().split('"')[1]):
					append_when_current_valid(current, menu, (_("Unpin Userbouquet"), self.toggleBouquet), level=2)
				else:
					append_when_current_valid(current, menu, (_("Pin Userbouquet"), self.toggleBouquet), level=2)
				append_when_current_valid(current, menu, (_("Reload services/bouquets list"), self.reloadServicesBouquets), level=2)
		if self.inBouquet:  # current list is editable?
			if csel.bouquet_mark_edit == OFF:
				if csel.movemode:
					append_when_current_valid(current, menu, (_("Disable move mode"), self.toggleMoveMode), level=0, key="6")
				else:
					append_when_current_valid(current, menu, (_("Enable move mode"), self.toggleMoveMode), level=0, key="6")
				if haveBouquets and not csel.entry_marked and not csel.movemode and current_root and not (current_root.flags & eServiceReference.isGroup) and current_sel_flags & eServiceReference.isDirectory and csel.isUserBouquetRef(current) and not csel.isFixedUserBouquetRef(current):
					appendWhenValid(current, menu, (_("Move To Bouquet"), self.moveBouquetSelected))
				if not csel.movemode and not inAlternativeList and not csel.channelMoveSelectMode:
					append_when_current_valid(current, menu, (_("Enable multi selection"), self.startChannelMoveSelect), level=0, key="9")
				if csel.entry_marked and not inAlternativeList:
					append_when_current_valid(current, menu, (_("Remove entry"), self.removeEntry), level=0, key="8")
					self.removeFunction = self.removeCurrentService
				if not csel.entry_marked and not self.inBouquetRootList and current_root and not (current_root.flags & eServiceReference.isGroup):
					if current.type != -1:
						menu.append(ChoiceEntryComponent("dummy", (_("Add marker"), self.showMarkerInputBox)))
					if haveBouquets and not csel.movemode:
						menu.append(ChoiceEntryComponent(key="1", text=(_("Add Sub-Bouquet"), self.showSubBouquetInputBox)))
						self.bouquetInputFunction = self.showSubBouquetInputBox
					if not csel.movemode:
						if haveBouquets:
							append_when_current_valid(current, menu, (_("Enable bouquet edit"), self.bouquetMarkStart), level=0)
						else:
							append_when_current_valid(current, menu, (_("Enable favourites edit"), self.bouquetMarkStart), level=0)
						if current_sel_flags & eServiceReference.isGroup:
							append_when_current_valid(current, menu, (_("Edit alternatives"), self.editAlternativeServices), level=2)
							append_when_current_valid(current, menu, (_("Show alternatives"), self.showAlternativeServices), level=2)
							append_when_current_valid(current, menu, (_("Remove all alternatives"), self.removeAlternativeServices), level=2)
						elif not current_sel_flags & (eServiceReference.isMarker | eServiceReference.isDirectory | eServiceReference.canDescent):  # No alternatives for a sub-bouquet.
							append_when_current_valid(current, menu, (_("Add alternatives"), self.addAlternativeServices), level=2)
			else:
				if csel.bouquet_mark_edit == EDIT_BOUQUET:
					if haveBouquets:
						append_when_current_valid(current, menu, (_("End bouquet edit"), self.bouquetMarkEnd), level=0)
						append_when_current_valid(current, menu, (_("Abort bouquet edit"), self.bouquetMarkAbort), level=0)
					else:
						append_when_current_valid(current, menu, (_("End favourites edit"), self.bouquetMarkEnd), level=0)
						append_when_current_valid(current, menu, (_("Abort favourites edit"), self.bouquetMarkAbort), level=0)
					if current_sel_flags & eServiceReference.isMarker:
						append_when_current_valid(current, menu, (_("Rename entry"), self.renameEntry), level=0, key="2")
						append_when_current_valid(current, menu, (_("Remove entry"), self.removeEntry), level=0, key="8")
						self.removeFunction = self.removeCurrentService
				else:
					append_when_current_valid(current, menu, (_("End alternatives edit"), self.bouquetMarkEnd), level=0)
					append_when_current_valid(current, menu, (_("Abort alternatives edit"), self.bouquetMarkAbort), level=0)

		menu.append(ChoiceEntryComponent("menu", (_("Settings..."), self.openSetup)))
		self["menu"] = ChoiceList(menu)

	def enforceMultiSelectMenu(self):
		self["menu"].setList(self.restrictedMultiSelectMenu)

	def insertEntry(self):
		if self.csel.bouquet_mark_edit != OFF or self.csel.entry_marked:
			return 0
		if self.inBouquetRootList:
			self.showBouquetInputBox()
		else:
			self.insertService()

	def set3DMode(self, value):
		playingref = self.session.nav.getCurrentlyPlayingServiceReference()
		if config.plugins.OSD3DSetup.mode.value == "auto" and (playingref and playingref == self.csel.getCurrentSelection()):
			from Plugins.SystemPlugins.OSD3DSetup.plugin import applySettings
			applySettings(value and "sidebyside" or config.plugins.OSD3DSetup.mode.value)

	def addDedicated3DFlag(self):
		eDVBDB.getInstance().addFlag(eServiceReference(self.csel.getCurrentSelection().toString()), FLAG_IS_DEDICATED_3D)
		eDVBDB.getInstance().reloadBouquets()
		self.set3DMode(True)
		self.close()

	def removeDedicated3DFlag(self):
		eDVBDB.getInstance().removeFlag(eServiceReference(self.csel.getCurrentSelection().toString()), FLAG_IS_DEDICATED_3D)
		eDVBDB.getInstance().reloadBouquets()
		self.set3DMode(False)
		self.close()

	def toggleVBI(self):
		Screens.InfoBar.InfoBar.instance.ToggleHideVBI(self.csel.getCurrentSelection())
		Screens.InfoBar.InfoBar.instance.showHideVBI()
		self.close()

	def toggleBouquet(self):
		Screens.InfoBar.InfoBar.instance.ToggleBouquet(self.csel.getCurrentSelection().toString().split('"')[1])
		self.close()

	def toggleStreamrelay(self):
		from enigma import eTimer
		Screens.InfoBar.InfoBar.instance.ToggleStreamrelay(self.csel.getCurrentSelection())
		self.csel.refreshServiceListTimer = eTimer()
		self.csel.refreshServiceListTimer.callback.append(self.csel.servicelist.resetRoot)
		self.csel.refreshServiceListTimer.start(100, True)
		self.close()

	def addCenterDVBSubsFlag(self):
		eDVBDB.getInstance().addFlag(eServiceReference(self.csel.getCurrentSelection().toString()), FLAG_CENTER_DVB_SUBS)
		eDVBDB.getInstance().reloadBouquets()
		config.subtitles.dvb_subtitles_centered.value = True
		self.close()

	def removeCenterDVBSubsFlag(self):
		eDVBDB.getInstance().removeFlag(eServiceReference(self.csel.getCurrentSelection().toString()), FLAG_CENTER_DVB_SUBS)
		eDVBDB.getInstance().reloadBouquets()
		config.subtitles.dvb_subtitles_centered.value = False
		self.close()

	def isProtected(self):
		return self.csel.protectContextMenu and config.ParentalControl.setuppinactive.value and config.ParentalControl.config_sections.context_menus.value

	def protectResult(self, answer):
		if answer:
			self.csel.protectContextMenu = False
		elif answer is not None:
			self.session.openWithCallback(self.close, MessageBox, _("The PIN code you entered is wrong."), MessageBox.TYPE_ERROR)
		else:
			self.close()

	def addNoAITranslationFlag(self):
		eDVBDB.getInstance().addFlag(eServiceReference(self.csel.getCurrentSelection().toString()), FLAG_NO_AI_TRANSLATION)
		eDVBDB.getInstance().reloadBouquets()
		self.close()

	def removeNoAITranslationFlag(self):
		eDVBDB.getInstance().removeFlag(eServiceReference(self.csel.getCurrentSelection().toString()), FLAG_NO_AI_TRANSLATION)
		eDVBDB.getInstance().reloadBouquets()
		self.close()

	def addServiceToBouquetOrAlternative(self):
		if self.addFunction:
			self.addFunction()
		else:
			return 0

	def getCurrentSelectionName(self):
		cur = self.csel.getCurrentSelection()
		if cur and cur.valid():
			name = eServiceCenter.getInstance().info(cur) and hasattr(eServiceCenter.getInstance().info(cur), "getName") and eServiceCenter.getInstance().info(cur).getName(cur) or ServiceReference(cur).getServiceName() or ""
			name = name.replace('\xc2\x86', '').replace('\xc2\x87', '')
			return name
		return ""

	def insertService(self):
		self.session.openWithCallback(self.insertServiceCallback, InsertService)

	def insertServiceCallback(self, answer=None):
		if answer:
			self.csel.insertService(answer)
			self.close()

	def removeEntry(self):
		if self.removeFunction and self.csel.servicelist.getCurrent() and self.csel.servicelist.getCurrent().valid():
			if self.csel.isSubBouquetRef(ref):
				# A sub-bouquet can't be restored like a deleted user bouquet, so always ask.
				self.session.openWithCallback(self.removeFunction, MessageBox, f"{_('Are you sure to remove this bouquet and all its sub-bouquets?')}\n{self.getCurrentSelectionName()}", default=False)
			elif self.csel.confirmRemove:
				list = [(_("yes"), True), (_("no"), False), (_("yes") + " " + _("and never ask in this session again"), "never")]
				if self.csel.channelMoveSelectMode:
					marked = self.csel.servicelist.getMarked()
					count = len(marked) if marked else 1
					message = _("Are you sure you want to remove %d selected entries?") % count
				else:
					message = f"{_('Are you sure to remove this entry?')}\n{self.getCurrentSelectionName()}"
				self.session.openWithCallback(self.removeFunction, MessageBox, message, list=list)
			else:
				self.removeFunction(True)
		else:
			return 0

	def removeCurrentService(self, answer):
		if answer:
			if answer == "never":
				self.csel.confirmRemove = False
			self.csel.removeCurrentService()
			self.close()

	def removeSatelliteService(self, answer):
		if answer:
			if answer == "never":
				self.csel.confirmRemove = False
			self.csel.removeSatelliteService()
			self.close()

	def removeBouquet(self, answer):
		if answer:
			if answer == "never":
				self.csel.confirmRemove = False
			if self.csel.movemode:
				self.csel.toggleMoveMode()
			self.csel.removeBouquet()
			eDVBDB.getInstance().reloadBouquets()
			self.close()

	def purgeDeletedBouquets(self):
		self.session.openWithCallback(self.purgeDeletedBouquetsCallback, MessageBox, _("Are you sure to purge all deleted user bouquets?"))

	def purgeDeletedBouquetsCallback(self, answer):
		if answer:
			# A damaged line must not block the purge for ever. Nobody knows which bouquet it links, so that file just stays.
			subBouquets = self.csel.getDeletedBouquetLinks(self.csel.getLinkedBouquetFilenames(), skipDamaged=True)
			if subBouquets is None:  # Keep all files, so the next try can find the sub-bouquets too.
				self.session.showError(_("Removing the bouquet files failed!"))
				self.close()
				return
			failed = False
			for file in listdir(scopeConfig):
				if file.startswith("userbouquet") and file.endswith(".del"):
					file = join(scopeConfig, file)
					print(f"[ChannelSelection] Permanently remove file '{file}'.")
					try:
						remove(file)
					except OSError as err:  # The file still links its sub-bouquets, so they are kept and it can be restored.
						print(f"[ChannelSelection] Error: Remove '{file}' failed! ({err})")
						failed = True
			if self.csel.removeOrphanSubBouquets(subBouquets) and failed:  # It shows its own errors.
				self.session.showError(_("Removing the bouquet files failed!"))
			self.close()

	def restoreDeletedBouquets(self):
		for file in listdir(scopeConfig):
			if file.startswith("userbouquet") and file.endswith(".del"):
				file = join(scopeConfig, file)
				print(f"[ChannelSelection] Restore file '{file[:-4]}'.")
				os.rename(file, file[:-4])
		eDVBDBInstance = eDVBDB.getInstance()
		eDVBDBInstance.setLoadUnlinkedUserbouquets(1)
		eDVBDBInstance.reloadBouquets()
		eDVBDBInstance.setLoadUnlinkedUserbouquets(int(config.misc.load_unlinked_userbouquets.value))
		parentalControl.bouquetsEdited()
		refreshServiceList()
		self.csel.showFavourites()
		self.close()

	def playMain(self):
		ref = self.csel.getCurrentSelection()
		if ref and ref.valid() and self.PiPAvailable and self.csel.dopipzap:
			self.csel.zap()
			self.csel.startServiceRef = None
			self.csel.startRoot = None
			self.csel.correctChannelNumber()
			self.close(True)
		else:
			return 0

	def okbuttonClick(self):
		self["menu"].getCurrent()[0][1]()

	def openSetup(self):
		self.session.openWithCallback(self.cancelClick, ChannelSelectionSetup)

	def cancelClick(self, dummy=False):
		self.close(False)

	def reloadServicesBouquets(self):
		eDVBDB.getInstance().reloadServicelist()
		eDVBDB.getInstance().reloadBouquets()
		parentalControl.bouquetsEdited()
		self.session.openWithCallback(self.close, MessageBox, _("The services/bouquets list is reloaded!"), MessageBox.TYPE_INFO, timeout=5)

	def showServiceInformations(self):
		current = self.csel.getCurrentSelection()
		if current.flags & eServiceReference.isGroup:
			playingref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
			if playingref and playingref == current:
				current = self.session.nav.getCurrentlyPlayingServiceReference()
			else:
				current = eServiceReference(GetWithAlternative(current.toString()))
		self.session.openWithCallback(self.close, ServiceInfo, current)

	def showSubservices(self):
		self.csel.enterSubservices(self.csel.getCurrentSelection(), self.subservices)
		self.close()

	def setStartupService(self):
		self.session.openWithCallback(self.setStartupServiceCallback, MessageBox, _("Set startup service"), list=[(_("Only on startup"), "startup"), (_("Also on standby"), "standby")])

	def setStartupServiceCallback(self, answer):
		if answer:
			config.servicelist.startupservice.value = self.csel.getCurrentSelection().toString()
			path = ';'.join([i.toString() for i in self.csel.servicePath])
			config.servicelist.startuproot.value = path
			config.servicelist.startupmode.value = config.servicelist.lastmode.value
			config.servicelist.startupservice_onstandby.value = answer == "standby"
			config.servicelist.save()
			configfile.save()
			self.close()

	def unsetStartupService(self):
		config.servicelist.startupservice.value = ''
		config.servicelist.startupservice_onstandby.value = False
		config.servicelist.save()
		configfile.save()
		self.close()

	def showBouquetInputBox(self):
		self.session.openWithCallback(self.bouquetInputCallback, VirtualKeyBoard, title=_("Please enter a name for the new bouquet"), text="", maxSize=False, visible_width=56, type=Input.TEXT)

	def bouquetInputCallback(self, bouquet):
		if bouquet is not None:
			self.csel.addBouquet(bouquet, None)
		self.close()

	def keyAddBouquet(self):
		self.bouquetInputFunction()

	def showSubBouquetInputBox(self):
		self.session.openWithCallback(self.subBouquetInputCallback, VirtualKeyboard, title=_("Please enter a name for the new sub-bouquet"), text="bouquetname", maxSize=False, visibleWidth=56, type=Input.TEXT)

	def subBouquetInputCallback(self, bouquet):
		if bouquet:
			self.csel.addSubBouquet(bouquet)
		self.close()

	def moveBouquetSelected(self):
		current = self.csel.getCurrentSelection()
		blocked = self.csel.getSubBouquetFilenames(current) | {self.csel.getBouquetFilename(current), self.csel.getBouquetFilename(self.csel.getRoot())}
		bouquets = [x for x in (self.csel.getBouquetList(recursive=True, includeRoot=True) or []) if self.csel.getBouquetFilename(x[1]) not in blocked]
		if bouquets:
			self.bsel = self.session.openWithCallback(self.bouquetSelClosed, BouquetSelector, bouquets, self.moveBouquetCallback)
		else:
			self.close()

	def moveBouquetCallback(self, destination):
		if destination:
			self.csel.moveBouquet(self.csel.getCurrentSelection(), destination)
		if self.bsel is not None:
			self.bsel.close(True)
		else:
			self.close()

	def addParentalProtection(self, service):
		self.parentalControl.protectService(service.toCompareString())
		if config.ParentalControl.hideBlacklist.value and not self.parentalControl.sessionPinCached:
			self.csel.servicelist.resetRoot()
		self.close()

	def removeParentalProtection(self, service):
		self.session.openWithCallback(boundFunction(self.pinEntered, service.toCompareString()), PinInput, pinList=[config.ParentalControl.servicepin[0].value], triesEntry=config.ParentalControl.retries.servicepin, title=_("Enter the service PIN"), windowTitle=_("Enter PIN code"))

	def pinEntered(self, service, answer):
		if answer:
			self.parentalControl.unProtectService(service)
			if config.ParentalControl.hideBlacklist.value and not self.parentalControl.sessionPinCached:
				self.csel.servicelist.resetRoot()
			self.close()
		elif answer is not None:
			self.session.openWithCallback(self.close, MessageBox, _("The PIN code you entered is wrong."), MessageBox.TYPE_ERROR)
		else:
			self.close()

	def unhideParentalServices(self):
		if self.csel.protectContextMenu:
			self.session.openWithCallback(self.unhideParentalServicesCallback, PinInput, pinList=[config.ParentalControl.servicepin[0].value], triesEntry=config.ParentalControl.retries.servicepin, title=_("Enter the service PIN"), windowTitle=_("Enter PIN code"))
		else:
			self.unhideParentalServicesCallback(True)

	def unhideParentalServicesCallback(self, answer):
		if answer:
			service = self.csel.servicelist.getCurrent()
			self.parentalControl.setSessionPinCached()
			self.parentalControl.hideBlacklist()
			self.csel.servicelist.resetRoot()
			self.csel.servicelist.setCurrent(service)
			self.close()
		elif answer is not None:
			self.session.openWithCallback(self.close, MessageBox, _("The PIN code you entered is wrong."), MessageBox.TYPE_ERROR)
		else:
			self.close()

	def showServiceInPiP(self, root=None, ref=None):
		newservice = ref or self.csel.getCurrentSelection()
		currentBouquet = root or self.csel.getRoot()
		if ref and root or (self.PiPAvailable and not self.csel.dopipzap and newservice and newservice.valid() and Components.ParentalControl.parentalControl.isServicePlayable(newservice, boundFunction(self.showServiceInPiP, root=currentBouquet), self.session)):
			if hasattr(self.session, 'pipshown') and self.session.pipshown and hasattr(self.session, 'pip'):
				del self.session.pip
			self.session.pip = self.session.instantiateDialog(PictureInPicture)
			self.session.pip.show()
			if self.session.pip.playService(newservice):
				self.session.pipshown = True
				self.session.pip.servicePath = self.csel.getCurrentServicePath()
				self.session.pip.servicePath[1] = currentBouquet
				self.close(True)
			else:
				self.session.pipshown = False
				del self.session.pip
				self.session.openWithCallback(self.close, MessageBox, _("Could not open Picture in Picture"), MessageBox.TYPE_ERROR)
		else:
			return 0

	def addServiceToBouquetSelected(self):
		bouquets = self.csel.getBouquetList(recursive=True)
		if bouquets is None:
			cnt = 0
		else:
			cnt = len(bouquets)
		if cnt > 1:  # show bouquet list
			self.bsel = self.session.openWithCallback(self.bouquetSelClosed, BouquetSelector, bouquets, self.addCurrentServiceToBouquet)
		elif cnt == 1:  # add to only one existing bouquet
			self.addCurrentServiceToBouquet(bouquets[0][1], closeBouquetSelection=False)

	def bouquetSelClosed(self, recursive):
		self.bsel = None
		if recursive:
			self.close(False)

	def removeSatelliteServices(self):
		self.csel.removeSatelliteServices()
		self.close()

	def copyCurrentToBouquetList(self):
		self.csel.copyCurrentToBouquetList()
		self.close()

	def copyCurrentToStreamRelay(self):
		self.csel.copyCurrentToStreamRelay()
		self.close()

	def showMarkerInputBox(self):
		self.session.openWithCallback(self.markerInputCallback, VirtualKeyBoard, title=_("Please enter a name for the new marker"), text="markername", maxSize=False, visible_width=56, type=Input.TEXT)

	def markerInputCallback(self, marker):
		if marker is not None:
			self.csel.addMarker(marker)
		self.close()

	def addCurrentServiceToBouquet(self, dest, closeBouquetSelection=True):
		self.csel.addServiceToBouquet(dest)
		if self.bsel is not None:
			self.bsel.close(True)
		else:
			self.close(closeBouquetSelection)  # close bouquet selection

	def renameEntry(self):
		if self.inBouquet and self.csel.servicelist.getCurrent() and self.csel.servicelist.getCurrent().valid() and not self.csel.entry_marked:
			self.csel.renameEntry()
			self.close()
		else:
			return 0

	def toggleMoveMode(self):
		if self.inBouquet and self.csel.servicelist.getCurrent() and self.csel.servicelist.getCurrent().valid():
			self.csel.toggleMoveMode()
			self.close()
		else:
			return 0

	def toggleMoveModeSelect(self):
		if self.csel.channelMoveSelectMode:
			self.cancelChannelMoveSelect()
		elif self.inBouquet and self.csel.bouquet_mark_edit == OFF and self.csel.servicelist.getCurrent() and self.csel.servicelist.getCurrent().valid():
			self.csel.toggleMoveMode(True)
			self.close()
		else:
			return 0

	def startChannelMoveSelect(self):
		self.csel.startChannelMoveSelect()
		self.close()

	def startOrMoveSelection(self):
		if self.csel.channelMoveSelectMode:
			self.moveChannelsToBouquetSelected()
		else:
			self.startChannelMoveSelect()

	def moveChannelsToBouquetSelected(self):
		self.csel.selectBouquetForChannelMove(True)
		self.close()

	def copyChannelsToBouquetSelected(self):
		self.csel.selectBouquetForChannelMove(False)
		self.close()

	def copySelectionShortcut(self):
		if self.csel.channelMoveSelectMode:
			self.copyChannelsToBouquetSelected()

	def cancelChannelMoveSelect(self):
		self.csel.cancelChannelMoveSelect()
		self.close()

	def bouquetMarkStart(self):
		self.csel.startMarkedEdit(EDIT_BOUQUET)
		self.close()

	def bouquetMarkEnd(self):
		self.csel.endMarkedEdit(abort=False)
		self.close()

	def bouquetMarkAbort(self):
		self.csel.endMarkedEdit(abort=True)
		self.close()

	def removeNewFoundFlag(self):
		eDVBDB.getInstance().removeFlag(self.csel.getCurrentSelection(), FLAG_SERVICE_NEW_FOUND)
		self.close()

	def removeAllNewFoundFlags(self):
		curpath = self.csel.getCurrentSelection().getPath()
		idx = curpath.find("satellitePosition == ")
		if idx != -1:
			tmp = curpath[idx + 21:]
			idx = tmp.find(')')
			if idx != -1:
				satpos = int(tmp[:idx])
				eDVBDB.getInstance().removeFlags(FLAG_SERVICE_NEW_FOUND, -1, -1, -1, satpos)
		self.close()

	def editAlternativeServices(self):
		self.csel.startMarkedEdit(EDIT_ALTERNATIVES)
		self.close()

	def showAlternativeServices(self):
		self.csel["Service"].editmode = True
		self.csel.enterPath(self.csel.getCurrentSelection())
		self.close()

	def removeAlternativeServices(self):
		self.csel.removeAlternativeServices()
		self.close()

	def addAlternativeServices(self):
		self.csel.addAlternativeServices()
		self.csel.startMarkedEdit(EDIT_ALTERNATIVES)
		self.close()

	def findCurrentlyPlayed(self):
		sel = self.csel.getCurrentSelection()
		if sel and sel.valid() and not self.csel.entry_marked:
			currentPlayingService = (hasattr(self.csel, "dopipzap") and self.csel.dopipzap) and self.session.pip.getCurrentService() or self.session.nav.getCurrentlyPlayingServiceOrGroup()
			if currentPlayingService:
				self.csel.servicelist.setCurrent(currentPlayingService, adjust=False)
				if self.csel.getCurrentSelection() != currentPlayingService:
					self.csel.setCurrentSelection(sel)
				self.close()
		else:
			return 0

	def runPlugin(self, plugin):
		plugin(session=self.session, service=self.csel.getCurrentSelection())
		self.close()


class SelectionEventInfo:
	def __init__(self):
		self["Service"] = self["ServiceEvent"] = ServiceEvent()
		self["Event"] = Event()
		self.servicelist.connectSelChanged(self.__selectionChanged)
		self.timer = eTimer()
		self.timer.callback.append(self.updateEventInfo)
		self.onShown.append(self.__selectionChanged)
		self.onHide.append(self.__stopTimer)
		self.currentBouquetPath = ""
		self.newBouquet = ""

	def __stopTimer(self):
		self.timer.stop()

	def __selectionChanged(self):
		self.timer.stop()
		if self.execing:
			self.update_root = False
			self.timer.start(100, True)

	def updateBouquetPath(self, newBouquetPath):
		if self.currentBouquetPath != newBouquetPath:
			self.currentBouquetPath = newBouquetPath
			if "FROM BOUQUET" in self.currentBouquetPath:
				currentBouquet = [x for x in self.currentBouquetPath.split(";") if x]
				currentBouquet = currentBouquet[-1] if currentBouquet else ""
				serviceHandler = eServiceCenter.getInstance()
				bouquet = eServiceReference(currentBouquet)
				info = serviceHandler.info(bouquet)
				name = info and info.getName(bouquet) or ""
			elif "FROM PROVIDERS" in self.currentBouquetPath:
				name = _("Provider")
			elif "FROM SATELLITES" in self.currentBouquetPath:
				name = _("Satellites")
			elif ") ORDER BY name" in self.currentBouquetPath:
				name = _("All Services")
			else:
				name = "N/A"
			if self.newBouquet != name:
				self.newBouquet = name
				self.session.nav.currentBouquetName = name

	def updateEventInfo(self):
		cur = self.getCurrentSelection()
		service = self["Service"]
		try:
			service.newService(cur)
			self["Event"].newEvent(service.event)
			if self.newBouquet:
				service.newBouquetName(self.newBouquet)
				self.newBouquet = ""
			if cur and service.event:
				if self.update_root and self.shown and self.getMutableList():
					root = self.getRoot()
					if root and hasattr(self, "editMode") and not self.editMode:
						self.clearPath()
						if self.bouquet_root:
							self.enterPath(self.bouquet_root)
						self.enterPath(root)
						self.setCurrentSelection(cur)
						self.update_root = False
				if not self.update_root:
					now = int(time())
					end_time = service.event.getBeginTime() + service.event.getDuration()
					if end_time > now:
						self.update_root = True
						self.timer.start((end_time - now) * 1000, True)
		except:
			pass


class ChannelSelectionEPG(InfoBarHotkey):
	def __init__(self):
		self.hotkeys = [("Info (EPG)", "info", "Infobar/openEventView"),
			("Info (EPG)" + " " + _("long"), "info_long", "Infobar/showEventInfoPlugins"),
			("EPG/Guide", "epg", "Plugins/Extensions/GraphMultiEPG/1"),
			("EPG/Guide" + " " + _("long"), "epg_long", "Infobar/showEventInfoPlugins")]
		self["ChannelSelectEPGActions"] = hotkeyActionMap(["ChannelSelectEPGActions"], dict((x[1], self.hotkeyGlobal) for x in self.hotkeys))
		self.eventViewEPG = self.start_bouquet = self.epg_bouquet = None
		self.currentSavedPath = []

	def getKeyFunctions(self, key):
		selection = eval("config.misc.hotkey." + key + ".value.split(',')")
		selected = []
		for x in selection:
			function = list(function for function in hotkey.functions if function[1] == x and function[2] == "EPG")
			if function:
				selected.append(function[0])
		return selected

	def runPlugin(self, plugin):
		Screens.InfoBar.InfoBar.instance.runPlugin(plugin)

	def getEPGPluginList(self, getAll=False):
		pluginlist = [(p.name, boundFunction(self.runPlugin, p), p.description or p.name) for p in plugins.getPlugins(where=PluginDescriptor.WHERE_EVENTINFO)
				if 'selectedevent' not in p.fnc.__code__.co_varnames] or []
		from Components.ServiceEventTracker import InfoBarCount
		if getAll or InfoBarCount == 1:
			pluginlist.append((_("Show EPG for current channel..."), self.openSingleServiceEPG, _("Display EPG list for current channel")))
		pluginlist.append((_("Multi EPG"), self.openMultiServiceEPG, _("Display EPG as MultiEPG")))
		pluginlist.append((_("Current event EPG"), self.openEventView, _("Display EPG info for current event")))
		return pluginlist

	def showEventInfoPlugins(self):
		pluginlist = self.getEPGPluginList()
		if pluginlist:
			self.session.openWithCallback(self.EventInfoPluginChosen, ChoiceBox, title=_("Please choose an extension..."), list=pluginlist, skin_name="EPGExtensionsList")
		else:
			self.openSingleServiceEPG()

	def EventInfoPluginChosen(self, answer):
		if answer is not None:
			answer[1]()

	def openEventView(self):
		epglist = []
		self.epglist = epglist
		ref = self.getCurrentSelection()
		epg = eEPGCache.getInstance()
		now_event = epg.lookupEventTime(ref, -1, 0)
		if now_event:
			epglist.append(now_event)
			next_event = epg.lookupEventTime(ref, -1, 1)
			if next_event:
				epglist.append(next_event)
		if epglist:
			self.eventViewEPG = self.session.openWithCallback(self.eventViewEPGClosed, EventViewEPGSelect, epglist[0], ServiceReference(ref), self.eventViewEPGCallback, self.openSingleServiceEPG, self.openMultiServiceEPG, self.openSimilarList)

	def eventViewEPGCallback(self, setEvent, setService, val):
		epglist = self.epglist
		if len(epglist) > 1:
			tmp = epglist[0]
			epglist[0] = epglist[1]
			epglist[1] = tmp
			setEvent(epglist[0])

	def eventViewEPGClosed(self, ret=False):
		self.eventViewEPG = None
		if ret:
			self.close()

	def openMultiServiceEPG(self):
		ref = self.getCurrentSelection()
		if ref:
			self.start_bouquet = self.epg_bouquet = self.servicelist.getRoot()
			self.savedService = ref
			self.currentSavedPath = self.servicePath[:]
			services = self.getServicesList(self.servicelist.getRoot())
			self.session.openWithCallback(self.SingleMultiEPGClosed, EPGSelection, services, self.zapToService, None, bouquetChangeCB=self.changeBouquetForMultiEPG)

	def openSingleServiceEPG(self):
		ref = self.getCurrentSelection()
		if ref:
			self.start_bouquet = self.epg_bouquet = self.servicelist.getRoot()
			self.savedService = ref
			self.currentSavedPath = self.servicePath[:]
			self.session.openWithCallback(self.SingleMultiEPGClosed, EPGSelection, ref, self.zapToService, serviceChangeCB=self.changeServiceCB, bouquetChangeCB=self.changeBouquetForSingleEPG)

	def openSimilarList(self, eventid, refstr):
		self.session.open(EPGSelection, refstr, None, eventid)

	def getServicesList(self, root):
		services = []
		servicelist = root and eServiceCenter.getInstance().list(root)
		if not servicelist is None:
			while True:
				service = servicelist.getNext()
				if not service.valid():
					break
				if service.flags & (eServiceReference.isDirectory | eServiceReference.isMarker):
					continue
				services.append(ServiceReference(service))
		return services

	def SingleMultiEPGClosed(self, ret=False):
		if ret:
			service = self.getCurrentSelection()
			if self.eventViewEPG:
				self.eventViewEPG.close(service)
			elif service is not None:
				self.close()
		else:
			if self.start_bouquet != self.epg_bouquet and len(self.currentSavedPath) > 0:
				self.clearPath()
				self.enterPath(self.bouquet_root)
				self.epg_bouquet = self.start_bouquet
				self.enterPath(self.epg_bouquet)
			self.setCurrentSelection(self.savedService)

	def changeBouquetForSingleEPG(self, direction, epg):
		if config.usage.multibouquet.value:
			inBouquet = self.getMutableList() is not None
			if inBouquet and len(self.servicePath) > 1:
				self.pathUp()
				if direction < 0:
					self.moveUp()
				else:
					self.moveDown()
				cur = self.getCurrentSelection()
				self.enterPath(cur)
				self.epg_bouquet = self.servicelist.getRoot()
				epg.setService(ServiceReference(self.getCurrentSelection()))

	def changeBouquetForMultiEPG(self, direction, epg):
		if config.usage.multibouquet.value:
			inBouquet = self.getMutableList() is not None
			if inBouquet and len(self.servicePath) > 1:
				self.pathUp()
				if direction < 0:
					self.moveUp()
				else:
					self.moveDown()
				cur = self.getCurrentSelection()
				self.enterPath(cur)
				self.epg_bouquet = self.servicelist.getRoot()
				services = self.getServicesList(self.epg_bouquet)
				epg.setServices(services)

	def changeServiceCB(self, direction, epg):
		beg = self.getCurrentSelection()
		while True:
			if direction > 0:
				self.moveDown()
			else:
				self.moveUp()
			cur = self.getCurrentSelection()
			if cur == beg or not (cur.flags & eServiceReference.isMarker):
				break
		epg.setService(ServiceReference(self.getCurrentSelection()))

	def zapToService(self, service, preview=False, zapback=False):
		if self.startServiceRef is None:
			self.startServiceRef = self.session.nav.getCurrentlyPlayingServiceOrGroup()
		if service is not None:
			if self.servicelist.getRoot() != self.epg_bouquet:
				self.servicelist.clearPath()
				if self.servicelist.bouquet_root != self.epg_bouquet:
					self.servicelist.enterPath(self.servicelist.bouquet_root)
				self.servicelist.enterPath(self.epg_bouquet)
			self.servicelist.setCurrent(service)
		if not zapback or preview:
			self.zap(enable_pipzap=True)
		if (self.dopipzap or zapback) and not preview:
			self.zapBack()
		if not preview:
			self.startServiceRef = None
			self.startRoot = None
			self.revertMode = None


class ChannelSelectionEdit:
	FIXED_USER_BOUQUETS = ("favourites", "LastScanned")  # Managed by enigma2 itself, they must stay on the top level.
	BOUQUET_SEARCH_DIRS = ("alternatives", "bouquets", "")  # Same search order as eDVBDB::loadBouquet().

	def __init__(self):
		self.entry_marked = False
		self.bouquet_mark_edit = OFF
		self.mutableList = None
		self.mutableListRoot = None  # The bouquet of self.mutableList.
		self.__marked = []
		self.saved_title = None
		self.saved_root = None
		self.current_ref = None
		self.editMode = False
		self.confirmRemove = True
		self.channelMoveSelectMode = False
		self.channelsToMove = []
		self.moveBouquetSelector = None
		self.channelMoveIsCopy = False

		class ChannelSelectionEditActionMap(ActionMap):
			def __init__(self, csel, contexts=[], actions={}, prio=0):
				ActionMap.__init__(self, contexts, actions, prio)
				self.csel = csel

			def action(self, contexts, action):
				if action == "cancel":
					self.csel.handleEditCancel()
					return 0  # fall-trough
				elif action == "ok":
					return 0  # fall-trough
				else:
					return ActionMap.action(self, contexts, action)

		self["ChannelSelectEditActions"] = ChannelSelectionEditActionMap(self, ["ChannelSelectEditActions", "OkCancelActions"],
			{
				"contextMenu": self.doContext,
			})

	def getMutableList(self, root=eServiceReference()):
		if not self.mutableList is None:
			return self.mutableList
		serviceHandler = eServiceCenter.getInstance()
		if not root.valid():
			root = self.getRoot()
		list = root and serviceHandler.list(root)
		if list is not None:
			return list.startEdit()
		return None

	def renameEntry(self):
		self.editMode = True
		cur = self.getCurrentSelection()
		if cur and cur.valid():
			name = eServiceCenter.getInstance().info(cur) and hasattr(eServiceCenter.getInstance().info(cur), "getName") and eServiceCenter.getInstance().info(cur).getName(cur) or ServiceReference(cur).getServiceName() or ""
			name = name.replace('\xc2\x86', '').replace('\xc2\x87', '')
			if name:
				self.session.openWithCallback(self.renameEntryCallback, VirtualKeyBoard, title=_("Please enter new name:"), text=name)
		else:
			return 0

	def renameEntryCallback(self, name):
		if name:
			mutableList = self.getMutableList()
			if mutableList:
				current = self.servicelist.getCurrent()
				current.setName(name)
				index = self.servicelist.getCurrentIndex()
				mutableList.removeService(current, False)
				mutableList.addService(current)
				mutableList.moveService(current, index)
				self.saveBouquet(mutableList, self.getRoot())
				self.servicelist.addService(current, True)
				self.servicelist.removeCurrent()
				if not self.servicelist.atEnd():
					self.servicelist.moveUp()

	def insertService(self, serviceref):
		current = self.servicelist.getCurrent()
		mutableList = self.getMutableList()
		if mutableList:
			if not mutableList.addService(serviceref, current):
				self.saveBouquet(mutableList, dest if dest.valid() else self.getRoot())
				self.servicelist.addService(serviceref, True)
				self.servicelist.resetRoot()

	def addMarker(self, name):
		current = self.servicelist.getCurrent()
		mutableList = self.getMutableList()
		cnt = 0
		while mutableList:
			ref = eServiceReference(eServiceReference.idDVB, eServiceReference.isMarker, cnt)
			ref.setName(name)
			if current and current.valid():
				if not mutableList.addService(ref, current):
					parentalControl.bouquetsEdited(self.getRoot())
					self.servicelist.addService(ref, True)
					self.saveBouquet(mutableList, self.getRoot())
					break
			elif not mutableList.addService(ref):
				self.servicelist.addService(ref, True)
				self.saveBouquet(mutableList, self.getRoot())
				break
			cnt += 1

	def addAlternativeServices(self):
		cur_service = ServiceReference(self.getCurrentSelection())
		end = self.atEnd()
		root = self.getRoot()
		cur_root = root and ServiceReference(root)
		mutableBouquet = cur_root.list().startEdit()
		if mutableBouquet:
			name = cur_service.getServiceName()
			flags = eServiceReference.isGroup | eServiceReference.canDescent | eServiceReference.mustDescent
			if self.mode == MODE_TV:
				ref = eServiceReference(eServiceReference.idDVB, flags, eServiceReferenceDVB.dTv)
				ref.setPath('FROM BOUQUET "alternatives.%s.tv" ORDER BY bouquet' % self.buildBouquetID(name))
			else:
				ref = eServiceReference(eServiceReference.idDVB, flags, eServiceReferenceDVB.dRadio)
				ref.setPath('FROM BOUQUET "alternatives.%s.radio" ORDER BY bouquet' % self.buildBouquetID(name))
			new_ref = ServiceReference(ref)
			if not mutableBouquet.addService(new_ref.ref, cur_service.ref):
				mutableBouquet.removeService(cur_service.ref)
				if not self.saveBouquet(mutableBouquet, root):
					eDVBDB.getInstance().reloadBouquets()  # Drop the change that was not saved.
					return
				eDVBDB.getInstance().reloadBouquets()
				mutableAlternatives = new_ref.list().startEdit()
				if mutableAlternatives:
					mutableAlternatives.setListName(name)
					if mutableAlternatives.addService(cur_service.ref):
						print(f"[ChannelSelection] Add '{cur_service.ref.toString()}' to new alternatives failed!")
					self.saveBouquet(mutableAlternatives, new_ref.ref)
					self.servicelist.addService(new_ref.ref, True)
					self.servicelist.removeCurrent()
					parentalControl.bouquetsEdited(root)
					if not end:
						self.servicelist.moveUp()
					if cur_service.ref.toString() == self.lastservice.value:
						self.saveChannel(new_ref.ref)
					if self.startServiceRef and cur_service.ref == self.startServiceRef:
						self.startServiceRef = new_ref.ref
				else:
					print("get mutable list for new created alternatives failed")
			else:
				print(f"[ChannelSelection] Add '{str}' to '{cur_root.getServiceName()}' failed!")
		else:
			print("bouquetlist is not editable")

	def addBouquet(self, bName, services):
		serviceHandler = eServiceCenter.getInstance()
		mutableBouquetList = serviceHandler.list(self.bouquet_root).startEdit()
		if mutableBouquetList:
			if self.mode == MODE_TV:
				bName = f"{bName} {_('(TV)')}"
				new_bouquet_ref = eServiceReference(service_types_tv_ref)
				new_bouquet_ref.setPath("FROM BOUQUET \"userbouquet.%s.tv\" ORDER BY bouquet" % self.buildBouquetID(bName))
			else:
				bName = f"{bName} {_('(Radio)')}"
				new_bouquet_ref = eServiceReference(service_types_radio_ref)
				new_bouquet_ref.setPath("FROM BOUQUET \"userbouquet.%s.radio\" ORDER BY bouquet" % self.buildBouquetID(bName))
			if not mutableBouquetList.addService(new_bouquet_ref):
				if not self.saveBouquet(mutableBouquetList, self.bouquet_root):
					eDVBDB.getInstance().reloadBouquets()  # Drop the change that was not saved.
					return
				eDVBDB.getInstance().reloadBouquets()
				mutableBouquet = serviceHandler.list(new_bouquet_ref).startEdit()
				if mutableBouquet:
					mutableBouquet.setListName(bName)
					if services is not None:
						for service in services:
							if mutableBouquet.addService(service):
								print(f"[ChannelSelection] Add '{service.toString()}' to new bouquet failed!")
					self.saveBouquet(mutableBouquet, new_bouquet_ref)
				else:
					print("get mutable list for new created bouquet failed")
				# do some voodoo to check if current_root is equal to bouquet_root
				cur_root = self.getRoot()
				str1 = cur_root and cur_root.getPath()
				pos1 = str1.find("FROM BOUQUET") if str1 else -1
				pos2 = self.bouquet_root.getPath().find("FROM BOUQUET")
				if pos1 != -1 and pos2 != -1 and str1[pos1:] == self.bouquet_rootstr[pos2:]:
					self.servicelist.addService(new_bouquet_ref)
					self.servicelist.resetRoot()
			else:
				print(f"[ChannelSelection] Add '{new_bouquet_ref.toString()}' to bouquets failed!")
		else:
			print("[ChannelSelection] The bouquet list is not editable.")

	def flushBouquet(self, mutableList, bouquet):
		# eDVBDB::loadBouquet() reads a bouquet from "alternatives" or "bouquets" first, but eBouquet::flushChanges()
		# always writes it to /etc/enigma2. Move the saved file over the one that is loaded, or the next reload of the
		# bouquets would read the old file again and the change would be lost.
		if mutableList is self.mutableList:  # In move mode the user can show another bouquet before the list is saved.
			bouquet = self.mutableListRoot
		started = int(time()) - 2  # Some file systems store the modification time in whole or even two seconds.
		if mutableList.flushChanges():
			return False
		filename = self.getBouquetFilename(bouquet)
		if filename:
			saved = join(scopeConfig, filename)
			for directory in self.BOUQUET_SEARCH_DIRS[:-1]:
				path = join(scopeConfig, directory, filename)
				if isfile(path):
					try:
						if stat(saved).st_mtime >= started:  # Only a file that was written just now.
							replace(saved, path)
						else:
							print(f"[ChannelSelection] Error: The saved bouquet '{saved}' was not found!")
							return False
					except OSError as err:
						print(f"[ChannelSelection] Error: Move '{saved}' to '{path}' failed! ({err})")
						return False
					break
		return True

	def saveBouquet(self, mutableList, bouquet=None):
		# A change that is not saved only lives in memory until the next reload of the bouquets, so tell the user.
		if not self.flushBouquet(mutableList, bouquet):
			print("[ChannelSelection] Error: Saving the bouquet failed!")
			self.session.showError(_("Saving the bouquet failed!"))  # A toast, it can be shown while dialogs close.
			return False
		return True

	def isSubBouquetRef(self, ref):
		return bool(ref and ref.flags & eServiceReference.canDescent and not ref.flags & eServiceReference.isGroup and (self.getBouquetFilename(ref) or "").startswith(self.SUB_BOUQUET_PREFIX))

	def isFixedUserBouquetRef(self, ref):
		filename = self.getBouquetFilename(ref) or ""
		return any(filename.startswith(f"{self.USER_BOUQUET_PREFIX}{name}.") for name in self.FIXED_USER_BOUQUETS)

	def getFollowingRef(self, bouquet, ref):
		"""Return the entry after ref in this bouquet, or an invalid reference for the end of the list."""
		serviceList = eServiceCenter.getInstance().list(bouquet)
		content = list((serviceList and serviceList.getContent("R")) or [])
		for index, entry in enumerate(content):
			if entry == ref:
				return content[index + 1] if index + 1 < len(content) else eServiceReference()
		return eServiceReference()

	def getBouquetFilePath(self, filename):
		for directory in self.BOUQUET_SEARCH_DIRS:
			path = join(scopeConfig, directory, filename)
			if isfile(path):
				return path
		return None

	def getSubBouquetFilenames(self, bouquet, visited=None):
		"""Return the file names of all bouquets below this bouquet (all levels)."""
		visited = set() if visited is None else visited
		serviceList = eServiceCenter.getInstance().list(bouquet)
		for ref in (serviceList and serviceList.getContent("R")) or []:
			if ref.flags & eServiceReference.canDescent and not ref.flags & eServiceReference.isGroup:  # The links that eDVBDB follows.
				filename = self.getBouquetFilename(ref)
				if filename and filename not in visited:
					visited.add(filename)
					self.getSubBouquetFilenames(ref, visited)
		return visited

	def getLinkedBouquetFilenames(self):
		"""Return the file names of all bouquets that can be reached from bouquets.tv and bouquets.radio."""
		linked = set()
		for root in (multibouquet_tv_ref, multibouquet_radio_ref):
			self.getSubBouquetFilenames(root, linked)
		return linked

	def getParentBouquetFilenames(self, filename):
		"""Return one parent file name per link, including repeated links in the same bouquet."""
		parents = []
		visited = set()
		pending = [multibouquet_tv_ref, multibouquet_radio_ref]
		while pending:
			bouquet = pending.pop()
			serviceList = eServiceCenter.getInstance().list(bouquet)
			for ref in (serviceList and serviceList.getContent("R")) or []:
				if ref.flags & eServiceReference.canDescent:
					refFilename = self.getBouquetFilename(ref)
					if refFilename == filename:
						parents.append(self.getBouquetFilename(bouquet))
					if not ref.flags & eServiceReference.isGroup and refFilename and refFilename not in visited:
						visited.add(refFilename)
						pending.append(ref)
		return parents

	def readBouquetLinks(self, path):
		"""Yield the file name of each bouquet that is linked in this bouquet file, or None for a line that can't be interpreted."""
		with open(path, encoding="UTF-8", errors="replace") as file:
			for line in file:
				if search(r"^#SERVICE(?!:? \d+:0:)", line):  # A normal service has no flags.
					ref = eServiceReference(line[10 if line.startswith("#SERVICE:") else 9:].rstrip("\r\n"))
					if not ref.valid():
						yield None
					elif ref.flags & eServiceReference.canDescent:
						# Like eDVBDB::loadBouquet(), also accept a file name or path without "FROM BOUQUET".
						filename = (self.getBouquetFilename(ref) or ref.getPath()).rsplit("/", 1)[-1]
						yield None if filename in ("", ".", "..") or "FROM BOUQUET" in filename or "\ufffd" in filename else filename

	def getDeletedBouquetLinks(self, loaded, skipDamaged=False, moved=None):
		"""Return the file names of all bouquets below the user bouquets that are not loaded, or None if they can't be read completely.

		moved is an optional tuple (source, filename): also search for other links to this loaded bouquet than the one in source."""
		# These are the deleted user bouquets ("userbouquet.*.del"), which can be restored, and user bouquets that eDVBDB
		# neither loads nor renames because bouquets.tv or bouquets.radio has a damaged line. Nobody knows which bouquet
		# this line links, so bouquets.tv and bouquets.radio are checked as well.
		linked = set()
		try:
			pending = [join(scopeConfig, x) for x in listdir(scopeConfig) if x in ("bouquets.tv", "bouquets.radio") or x.startswith("userbouquet") and x.endswith((".del", ".tv", ".radio")) and x not in loaded]
			movedSource, movedFilename = moved or (None, None)
			while pending:
				path = pending.pop()
				ignored = loaded if path == join(scopeConfig, movedSource or "") else loaded - {movedFilename}
				for filename in set(self.readBouquetLinks(path)) - linked - ignored:
					if filename:
						linked.add(filename)
						linkedPath = self.getBouquetFilePath(filename)
						if linkedPath:
							pending.append(linkedPath)
					elif not skipDamaged:
						print(f"[ChannelSelection] Error: A link in '{path}' is damaged!")
						return None
		except OSError as err:
			print(f"[ChannelSelection] Error: Read the links of the deleted bouquets failed! ({err})")
			return None
		return linked

	def getBouquetPath(self, root, filename, visited=None):
		"""Return the references from below root down to the bouquet with this file name, or None if it is not found."""
		visited = set() if visited is None else visited
		serviceList = eServiceCenter.getInstance().list(root)
		for ref in (serviceList and serviceList.getContent("R")) or []:
			if ref.flags & eServiceReference.isDirectory and not ref.flags & eServiceReference.isGroup:
				refFilename = self.getBouquetFilename(ref)
				if refFilename == filename:
					return [ref]
				if refFilename and refFilename not in visited:
					visited.add(refFilename)
					path = self.getBouquetPath(ref, filename, visited)
					if path is not None:
						return [ref] + path
		return None

	def getFreeBouquetFilename(self, prefix, bouquetID, extension):
		existing = self.getLinkedBouquetFilenames()  # A link to a missing file must not be reused for a new bouquet.
		for directory in self.BOUQUET_SEARCH_DIRS:
			try:
				existing |= set(listdir(join(scopeConfig, directory)))
			except OSError:
				pass
		filename = f"{prefix}{bouquetID}{extension}"
		count = 1
		while filename in existing or f"{filename}.del" in existing:
			filename = f"{prefix}{bouquetID}_{count}{extension}"
			count += 1
		return filename

	def addSubBouquet(self, name):  # Add a new bouquet into the current bouquet, before the selected entry.
		mutableList = self.getMutableList()
		if mutableList is None:
			print("[ChannelSelection] The bouquet is not editable.")
			return
		if self.mode == MODE_TV:
			ref = eServiceReference(service_types_tv_ref)
			extension = ".tv"
		else:
			ref = eServiceReference(service_types_radio_ref)
			extension = ".radio"
		filename = self.getFreeBouquetFilename(self.SUB_BOUQUET_PREFIX, self.buildBouquetID(name), extension)
		ref.setPath(f"FROM BOUQUET \"{filename}\" ORDER BY bouquet")
		current = self.servicelist.getCurrent()
		if (mutableList.addService(ref, current) if current and current.valid() else mutableList.addService(ref)):
			print(f"[ChannelSelection] Add '{ref.toString()}' to the current bouquet failed!")
			return
		root = self.getRoot()
		if not self.saveBouquet(mutableList, root):
			mutableList.removeService(ref, False)
			return
		eDVBDB.getInstance().reloadBouquets()  # This creates the (still empty) bouquet in the database.
		serviceList = eServiceCenter.getInstance().list(ref)
		mutableBouquet = serviceList and serviceList.startEdit()
		if mutableBouquet:
			mutableBouquet.setListName(name)
			created = self.saveBouquet(mutableBouquet, ref)  # This writes the bouquet file.
		else:
			print(f"[ChannelSelection] Get mutable list for new created sub-bouquet '{filename}' failed!")
			self.session.showError(_("Saving the bouquet failed!"))
			created = False
		if not created:  # Without its file the link in the parent is broken, so remove it again.
			serviceList = eServiceCenter.getInstance().list(root)  # The reload invalidated the old mutable list.
			parentEdit = serviceList and serviceList.startEdit()
			if not parentEdit or parentEdit.removeService(ref, False) or not self.flushBouquet(parentEdit, root):
				print(f"[ChannelSelection] Error: Remove the link to the missing sub-bouquet '{filename}' failed!")
			eDVBDB.getInstance().reloadBouquets()
			self.servicelist.resetRoot()
			return
		if parentalControl.filesOpened and root.toCompareString() in parentalControl.blacklist:  # The new bouquet inherits the protection.
			parentalControl.addServiceToList(ref.toCompareString(), TYPE_BOUQUETSERVICE, parentalControl.blacklist)
		self.servicelist.resetRoot()
		self.servicelist.setCurrent(ref)

	def moveBouquet(self, ref, destination):  # Move a bouquet from the current list into another bouquet or to the top level.
		source = self.getRoot()
		servicePath = self.servicePath[:]
		index = self.servicelist.getCurrentIndex()
		filename = self.getBouquetFilename(ref)
		destinationFilename = self.getBouquetFilename(destination)
		if not source or not filename or not destinationFilename or destinationFilename == self.getBouquetFilename(source):
			return False
		if destinationFilename == filename or destinationFilename in self.getSubBouquetFilenames(ref):
			print(f"[ChannelSelection] The bouquet '{filename}' can't be moved into itself or into one of its sub-bouquets!")
			return False
		toTopLevel = destination == self.bouquet_root
		newFilename = filename
		if not toTopLevel and filename.startswith(self.USER_BOUQUET_PREFIX):  # See SUB_BOUQUET_PREFIX.
			if self.isFixedUserBouquetRef(ref):
				return False
			if self.getParentBouquetFilenames(filename) != [self.getBouquetFilename(source)]:  # removeService() removes only one link.
				return self.moveBouquetFailed(f"Can't rename '{filename}' because the source must contain the only link to it!")
			deletedLinks = self.getDeletedBouquetLinks(self.getLinkedBouquetFilenames(), moved=(self.getBouquetFilename(source), filename))
			if deletedLinks is None or filename in deletedLinks:  # It would be missing after the deleted bouquet is restored.
				return self.moveBouquetFailed(f"The bouquet '{filename}' is or can be linked from a deleted bouquet, so it can't be renamed!")
			bouquetID, extension = filename[len(self.USER_BOUQUET_PREFIX):].rsplit(".", 1)
			newFilename = self.getFreeBouquetFilename(self.SUB_BOUQUET_PREFIX, bouquetID, f".{extension}")
		oldPath = self.getBouquetFilePath(filename)
		if newFilename != filename and not oldPath:
			print(f"[ChannelSelection] The bouquet file '{filename}' was not found!")
			return False
		newRef = eServiceReference(ref)
		if newFilename != filename:
			newRef.setPath(ref.getPath().replace(f"\"{filename}\"", f"\"{newFilename}\""))
		serviceHandler = eServiceCenter.getInstance()
		destinationList = serviceHandler.list(destination)
		destinationEdit = destinationList and destinationList.startEdit()
		sourceEdit = self.getMutableList()
		if not destinationEdit or sourceEdit is None:
			print("[ChannelSelection] The bouquets are not editable.")
			return False
		sourceFilename = self.getBouquetFilename(source)
		following = self.getFollowingRef(source, ref)
		newPath = join(scopeConfig, newFilename)
		oldCompare = ref.toCompareString()
		newCompare = newRef.toCompareString()
		blacklist = parentalControl.blacklist
		protectionEdited = oldCompare in blacklist or destination.toCompareString() in blacklist
		protectionRenamed = newFilename != filename and TYPE_BOUQUET in blacklist.get(oldCompare, [])
		# An inherited protection is only released if the bouquet leaves a protected bouquet. If it is moved from a free one,
		# the protection was kept on purpose, see rebuildBlacklist().
		protectionLost = TYPE_BOUQUETSERVICE in blacklist.get(oldCompare, []) and source.toCompareString() in blacklist

		def rollback(message, renamed=True, added=True, destinationSaved=False):
			if added:  # An add fails if the destination already links the bouquet, that link has to stay.
				destinationEdit.removeService(newRef, False)
			if destinationSaved and not self.flushBouquet(destinationEdit, destination):
				print(f"[ChannelSelection] Restore '{destinationFilename}' failed!")
			if renamed and newFilename != filename:
				try:
					rename(newPath, oldPath)
				except OSError as err:
					print(f"[ChannelSelection] Rename '{newPath}' back to '{oldPath}' failed! ({err})")
			if protectionRenamed:
				parentalControl.removeServiceFromList(newCompare, TYPE_BOUQUET, blacklist)
				parentalControl.save()
			return self.moveBouquetFailed(message)

		# An own protection is saved with the file name. Save the new name first, so a failure never loses the protection.
		if protectionRenamed:
			parentalControl.addServiceToList(newCompare, TYPE_BOUQUET, blacklist)
			if not parentalControl.save():
				return rollback("Save the parental control blacklist failed!", renamed=False, added=False)
		if newFilename != filename:
			try:
				rename(oldPath, newPath)
			except OSError as err:
				return rollback(f"Rename '{oldPath}' to '{newPath}' failed! ({err})", renamed=False, added=False)
		# Save the destination first, so a failure never loses the bouquet.
		if destinationEdit.addService(newRef):
			return rollback(f"Add '{newRef.toString()}' to '{destinationFilename}' failed!", added=False)
		if not self.flushBouquet(destinationEdit, destination):
			return rollback(f"Save '{destinationFilename}' failed!")
		if sourceEdit.removeService(ref, False):  # False = keep the bouquet file, removeService() renames it to "*.del" by default.
			return rollback(f"Remove '{ref.toString()}' from '{sourceFilename}' failed!", destinationSaved=True)
		if not self.flushBouquet(sourceEdit, source):
			if sourceEdit.addService(ref, following):
				print(f"[ChannelSelection] Restore '{ref.toString()}' in '{sourceFilename}' failed!")
			return rollback(f"Save '{sourceFilename}' failed!", destinationSaved=True)
		eDVBDB.getInstance().reloadBouquets()
		self.updateSavedRoots(filename, newRef, destination, sourceFilename)
		if newFilename != filename:
			for protection in blacklist.pop(oldCompare, []):
				parentalControl.addServiceToList(newCompare, protection, blacklist)
		if protectionRenamed:
			parentalControl.save()  # If this fails, the file still has both names.
		if protectionEdited:
			movedServices = {}
			if protectionLost:
				parentalControl.serviceMethodWrapper(newCompare, parentalControl.addServiceToList, movedServices)
			parentalControl.rebuildBlacklist(movedServices)  # The bouquet can have a new inherited protection now.
		self.servicePath[:] = servicePath  # The parental control can have opened the list of the current service.
		self.setRoot(source)
		self.servicelist.moveToIndex(index)
		return True

	def moveBouquetFailed(self, message):
		print(f"[ChannelSelection] {message}")
		self.session.showError(_("Moving the bouquet failed!"))  # A toast, a modal MessageBox can't be opened while the menus close.
		return False

	def updateSavedRoots(self, filename, newRef, destination, sourceFilename):
		# A saved root is a list of references from the top level down to a bouquet ("root;bouquet;sub-bouquet;").
		# Entries from the moved bouquet on get the path of its new parent, the entries below it stay unchanged.
		# If another bouquet links the moved bouquet too, a saved root with this other bouquet is still valid.
		destinationPath = [] if destination == self.bouquet_root else self.getBouquetPath(self.bouquet_root, self.getBouquetFilename(destination))
		if destinationPath is None:
			print(f"[ChannelSelection] The path to '{self.getBouquetFilename(destination)}' was not found!")
			return
		renamed = self.getBouquetFilename(newRef) != filename  # No other bouquet links it then, and the old name does not exist any more.
		for item in (config.tv.lastroot, config.radio.lastroot, config.servicelist.startuproot):
			entries = [eServiceReference(x) for x in item.value.split(";") if x]
			for index in range(1, len(entries)):
				if self.getBouquetFilename(entries[index]) == filename and (renamed or self.getBouquetFilename(entries[index - 1]) == sourceFilename):
					entries[1:index + 1] = destinationPath + [newRef]
					item.value = f"{';'.join(x.toString() for x in entries)};"
					item.save()
					break

	def removeOrphanSubBouquets(self, candidates):
		# eBouquet::removeService() only renames the removed bouquet itself to "*.del", its own sub-bouquets stay as
		# unreachable files, and a "subbouquet.*.del" file can't be restored like a user bouquet (it is not linked
		# from bouquets.tv / bouquets.radio). So delete the removed sub-bouquet and all its sub-bouquets as soon as
		# they can't be reached any more.
		# A deleted user bouquet can be restored, so its sub-bouquets are kept until it is purged.
		# No reloadBouquets() here: it would invalidate a mutable list that move mode still holds.
		# The parent is already saved at this point, so a file that can't be deleted only stays as an unreachable file.
		loaded = self.getLinkedBouquetFilenames()
		deletedLinks = self.getDeletedBouquetLinks(loaded)
		if deletedLinks is None:  # Nobody knows if a deleted user bouquet still needs these files.
			self.session.showError(_("Removing the bouquet files failed!"))
			return False
		failed = []
		for filename in sorted({x for x in candidates if x.startswith(self.SUB_BOUQUET_PREFIX)} - loaded - deletedLinks):
			for path in [join(scopeConfig, x, filename) for x in self.BOUQUET_SEARCH_DIRS] + [join(scopeConfig, f"{filename}.del")]:
				if isfile(path):
					print(f"[ChannelSelection] Remove sub-bouquet file '{path}'.")
					try:
						remove(path)
					except OSError as err:
						print(f"[ChannelSelection] Error: Remove '{path}' failed! ({err})")
						failed.append(path)
		if failed:
			self.session.showError(_("Removing the bouquet files failed!"))  # The caller refreshes the service list.
		return not failed

	def copyCurrentToBouquetList(self):
		provider = ServiceReference(self.getCurrentSelection())
		providerName = provider.getServiceName()
		serviceHandler = eServiceCenter.getInstance()
		services = serviceHandler.list(provider.ref)
		self.addBouquet(providerName, services and services.getContent('R', True))

	def copyCurrentToStreamRelay(self):
		provider = ServiceReference(self.getCurrentSelection())
		serviceHandler = eServiceCenter.getInstance()
		services = serviceHandler.list(provider.ref)
		Screens.InfoBar.InfoBar.instance.ToggleStreamrelay(services and services.getContent("R", True))

	def removeAlternativeServices(self):
		cur_service = ServiceReference(self.getCurrentSelection())
		end = self.atEnd()
		root = self.getRoot()
		cur_root = root and ServiceReference(root)
		list = cur_service.list()
		first_in_alternative = list and list.getNext()
		if first_in_alternative:
			edit_root = cur_root and cur_root.list().startEdit()
			if edit_root:
				if not edit_root.addService(first_in_alternative, cur_service.ref):
					self.servicelist.addService(first_in_alternative, True)
					if cur_service.ref.toString() == self.lastservice.value:
						self.saveChannel(first_in_alternative)
					if self.startServiceRef and cur_service.ref == self.startServiceRef:
						self.startServiceRef = first_in_alternative
				else:
					print("couldn't add first alternative service to current root")
			else:
				print("couldn't edit current root!!")
		else:
			print("remove empty alternative list !!")
		self.removeBouquet()
		if not end:
			self.servicelist.moveUp()

	def removeBouquet(self):
		refstr = self.getCurrentSelection().toString()
		print(f"[ChannelSelection] removeBouquet {refstr}")
		pos = refstr.find('FROM BOUQUET "')
		filename = None
		self.removeCurrentService(bouquet=True)

	def removeSatelliteService(self):
		current = self.getCurrentSelection()
		eDVBDB.getInstance().removeService(current)
		refreshServiceList()
		if not self.atEnd():
			self.servicelist.moveUp()

	def removeSatelliteServices(self):
		current = self.getCurrentSelection()
		unsigned_orbpos = current.getUnsignedData(4) >> 16
		if unsigned_orbpos == 0xFFFF:
			messageText = _("Are you sure to remove all cable services?")
		elif unsigned_orbpos == 0xEEEE:
			messageText = _("Are you sure to remove all terrestrial services?")
		else:
			if unsigned_orbpos > 1800:
				orbpos = _("%.1f° W") % ((3600 - unsigned_orbpos) / 10.0)
			else:
				orbpos = _("%.1f° E") % (unsigned_orbpos / 10.0)
			# TRANSLATORS: The user is asked to delete all satellite services from a specific orbital position after a configuration change
			messageText = _("Are you sure to remove all %s services?") % orbpos
		self.session.openWithCallback(self.removeSatelliteServicesCallback, MessageBox, messageText)

	def removeSatelliteServicesCallback(self, answer):
		if answer:
			currentIndex = self.servicelist.getCurrentIndex()
			current = self.getCurrentSelection()
			unsigned_orbpos = current.getUnsignedData(4) >> 16
			if unsigned_orbpos == 0xFFFF:
				eDVBDB.getInstance().removeServices(int("0xFFFF0000", 16) - 0x100000000)
			elif unsigned_orbpos == 0xEEEE:
				eDVBDB.getInstance().removeServices(int("0xEEEE0000", 16) - 0x100000000)
			else:
				curpath = current.getPath()
				idx = curpath.find("satellitePosition == ")
				if idx != -1:
					tmp = curpath[idx + 21:]
					idx = tmp.find(')')
					if idx != -1:
						satpos = int(tmp[:idx])
						eDVBDB.getInstance().removeServices(-1, -1, -1, satpos)
			refreshServiceList()
			if hasattr(self, 'showSatellites'):
				self.showSatellites()
				self.servicelist.moveToIndex(currentIndex)
				if currentIndex != self.servicelist.getCurrentIndex():
					self.servicelist.instance.moveSelection(self.servicelist.instance.moveEnd)

#  multiple marked entry stuff ( edit mode, later multiepg selection )
	def startMarkedEdit(self, type):
		self.savedPath = self.servicePath[:]
		if type == EDIT_ALTERNATIVES:
			self.current_ref = self.getCurrentSelection()
			self.enterPath(self.current_ref)
		self.mutableList = self.getMutableList()
		self.mutableListRoot = self.getRoot()
		# add all services from the current list to internal marked set in listboxservicecontent
		self.clearMarks()  # this clears the internal marked set in the listboxservicecontent
		if type == EDIT_ALTERNATIVES:
			self.bouquet_mark_edit = EDIT_ALTERNATIVES
			self.functiontitle = ' ' + _("[alternative edit]")
		else:
			self.bouquet_mark_edit = EDIT_BOUQUET
			if config.usage.multibouquet.value:
				self.functiontitle = ' ' + _("[bouquet edit]")
			else:
				self.functiontitle = ' ' + _("[favourite edit]")
		self.compileTitle()
		self.__marked = self.servicelist.getRootServices()
		for x in self.__marked:
			self.servicelist.addMarked(eServiceReference(x))
		self["Service"].editmode = True

	def endMarkedEdit(self, abort):
		if not abort and self.mutableList is not None:
			new_marked = set(self.servicelist.getMarked())
			old_marked = set(self.__marked)
			removed = old_marked - new_marked
			added = new_marked - old_marked
			changed = False
			for x in removed:
				changed = True
				self.mutableList.removeService(eServiceReference(x))
			for x in added:
				changed = True
				self.mutableList.addService(eServiceReference(x))
			if added:
				parentalControl.bouquetsEdited(self.current_ref or self.savedPath[-1])
			if changed:
				if self.bouquet_mark_edit == EDIT_ALTERNATIVES and not new_marked and self.__marked:
					self.mutableList.addService(eServiceReference(self.__marked[0]))
				self.saveBouquet(self.mutableList, self.getRoot())
		self.__marked = []
		self.clearMarks()
		self.bouquet_mark_edit = OFF
		self.mutableList = None
		self.functiontitle = ""
		self.compileTitle()
		# self.servicePath is just a reference to servicePathTv or Radio...
		# so we never ever do use the asignment operator in self.servicePath
		del self.servicePath[:]  # remove all elements
		self.servicePath += self.savedPath  # add saved elements
		del self.savedPath
		self.setRoot(self.servicePath[-1])
		if self.current_ref:
			self.setCurrentSelection(self.current_ref)
			self.current_ref = None

	def clearMarks(self):
		self.servicelist.clearMarks()

	def doMark(self):
		ref = self.servicelist.getCurrent()
		if ref.flags & eServiceReference.canDescent and not ref.flags & eServiceReference.isGroup:  # A bouquet is not a service.
			return
		if self.servicelist.isMarked(ref):
			self.servicelist.removeMarked(ref)
		else:
			self.servicelist.addMarked(ref)

	def buildBouquetID(self, str):
		tmp = str.lower()
		name = ""
		for c in tmp:
			if ("a" <= c <= "z") or ("0" <= c <= "9"):
				name += c
			else:
				name += "_"
		return name

	def removeCurrentEntry(self, bouquet=False):
		ref = self.servicelist.getCurrent()
		if self.isSubBouquetRef(ref):  # A sub-bouquet can't be restored like a deleted user bouquet, so always ask.
			self.session.openWithCallback(boundFunction(self.removeCurrentEntryCallback, bouquet), MessageBox, f"{_('Are you sure to remove this bouquet and all its sub-bouquets?')}\n{ServiceReference(ref).getServiceName()}", default=False)
		elif self.confirmRemove:
			list = [(_("yes"), True), (_("no"), False), (_("yes") + " " + _("and never ask in this session again"), "never")]
			self.session.openWithCallback(boundFunction(self.removeCurrentEntryCallback, bouquet), MessageBox, _("Are you sure to remove this entry?"), list=list)
		else:
			self.removeCurrentEntryCallback(bouquet, True)

	def removeCurrentEntryCallback(self, bouquet, answer):
		if answer:
			if answer == "never":
				self.confirmRemove = False
			if bouquet:
				self.removeBouquet()
			else:
				self.removeCurrentService()

	def removeCurrentService(self, bouquet=False):
		if self.movemode and self.entry_marked:
			self.toggleMoveMarked()  # unmark current entry
		self.editMode = True
		if self.channelMoveSelectMode:
			marked = self.servicelist.getMarked()
			refs = [eServiceReference(x) for x in marked] if marked else [self.servicelist.getCurrent()]
			mutableList = self.getMutableList()
			if mutableList is not None:
				for ref in refs:
					if ref.valid():
						mutableList.removeService(ref)
				mutableList.flushChanges()
				self.servicelist.resetRoot()
			else:
				db = eDVBDB.getInstance()
				for ref in refs:
					if ref.valid():
						db.removeService(ref)
				refreshServiceList()
			self.cancelChannelMoveSelect()
			return
		ref = self.servicelist.getCurrent()
		mutableList = self.getMutableList()
		if ref.valid() and mutableList is not None:
			subBouquets = None
			if self.isSubBouquetRef(ref):
				subBouquets = self.getSubBouquetFilenames(ref) | {self.getBouquetFilename(ref)}
				following = self.getFollowingRef(self.getRoot(), ref)
			# A sub-bouquet can be linked from more than one bouquet, so removeService() must not rename its file to
			# "*.del". removeOrphanSubBouquets() deletes the files once nothing links them any more.
			if not mutableList.removeService(ref, subBouquets is None):
				if subBouquets:
					if not self.flushBouquet(mutableList, self.getRoot()):
						print(f"[ChannelSelection] Save the bouquet after removing '{ref.toString()}' failed!")
						mutableList.addService(ref, following)
						self.session.showError(_("Removing the bouquet failed!"))
						return
					self.removeOrphanSubBouquets(subBouquets)
				else:
					self.saveBouquet(mutableList, self.getRoot())  # FIXME: Don't flush on each single removed service.
				self.servicelist.removeCurrent()
				self.servicelist.resetRoot()
				playingref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
				if not bouquet and playingref and ref == playingref:
					self.channelSelected(doClose=False)

	def addServiceToBouquet(self, dest, service=None):
		mutableList = self.getMutableList(dest)
		if not mutableList is None:
			if service is None:  # use current selected service
				service = self.servicelist.getCurrent()
			if not mutableList.addService(service):
				mutableList.flushChanges()
				# do some voodoo to check if current_root is equal to dest
				cur_root = self.getRoot()
				str1 = cur_root and cur_root.toString() or -1
				str2 = dest.toString()
				pos1 = str1.find("FROM BOUQUET")
				pos2 = str2.find("FROM BOUQUET")
				if pos1 != -1 and pos2 != -1 and str1[pos1:] == str2[pos2:]:
					self.servicelist.addService(service)
				parentalControl.bouquetsEdited(dest)
				self.servicelist.resetRoot()

	def toggleMoveMode(self, select=False):
		self.editMode = True
		if self.movemode:
			if self.entry_marked:
				self.toggleMoveMarked()  # unmark current entry
			self.movemode = False
			self.saveBouquet(self.mutableList, self.getRoot())  # FIXME: Add check if changes was made.
			self.mutableList = None
			self.functiontitle = ""
			self.compileTitle()
			self.saved_title = None
			self.servicelist.resetRoot()
			self.servicelist.l.setHideNumberMarker(config.usage.hide_number_markers.value)
			self.setCurrentSelection(self.servicelist.getCurrent())
		else:
			self.mutableList = self.getMutableList()
			self.mutableListRoot = self.getRoot()
			self.movemode = True
			select and self.toggleMoveMarked()
			self.saved_title = self.getTitle()
			self.functiontitle = ' ' + _("[move mode]")
			self.compileTitle()
			self.servicelist.l.setHideNumberMarker(False)
			self.setCurrentSelection(self.servicelist.getCurrent())
		self["Service"].editmode = True

	def handleEditCancel(self):
		if self.movemode:  # movemode active?
			self.toggleMoveMode()  # disable move mode
		elif self.bouquet_mark_edit != OFF:
			self.endMarkedEdit(True)  # abort edit mode
		elif self.channelMoveSelectMode:
			self.cancelChannelMoveSelect()

	def toggleMoveMarked(self):
		if self.entry_marked:
			self.servicelist.setCurrentMarked(False)
			self.entry_marked = False
			self.pathChangeDisabled = False  # re-enable path change
		else:
			self.servicelist.setCurrentMarked(True)
			self.entry_marked = True
			self.pathChangeDisabled = True  # no path change allowed in movemod

	def startChannelMoveSelect(self):
		self.channelMoveSelectMode = True
		self.clearMarks()
		self.functiontitle = ' ' + _("[select channels to move]")
		self.compileTitle()
		self["Service"].editmode = True

	def toggleChannelMoveMark(self):
		ref = self.servicelist.getCurrent()
		if ref and ref.valid():
			if self.servicelist.isMarked(ref):
				self.servicelist.removeMarked(ref)
			else:
				self.servicelist.addMarked(ref)

	def cancelChannelMoveSelect(self):
		self.channelMoveSelectMode = False
		self.channelsToMove = []
		self.clearMarks()
		self.functiontitle = ""
		self.compileTitle()

	def collectBouquetFolders(self, root, prefix="", maxDepth=4):
		result = []
		serviceHandler = eServiceCenter.getInstance()
		lst = serviceHandler.list(root)
		if lst is None:
			return result
		while True:
			s = lst.getNext()
			if not s.valid():
				break
			if s.flags & eServiceReference.isDirectory and not s.flags & eServiceReference.isInvisible:
				info = serviceHandler.info(s)
				name = (info and info.getName(s)) or ServiceReference(s).getServiceName() or ""
				name = name.replace('\xc2\x86', '').replace('\xc2\x87', '')
				path = prefix + name
				result.append((path, s))
				if maxDepth > 0:
					result += self.collectBouquetFolders(s, path + " > ", maxDepth - 1)
		return result

	def selectBouquetForChannelMove(self, doMove=True):
		marked = self.servicelist.getMarked()
		if not marked:
			cur = self.servicelist.getCurrent()
			if cur and cur.valid():
				marked = [cur.toString()]
		self.channelsToMove = [eServiceReference(x) for x in marked]
		if not self.channelsToMove:
			self.cancelChannelMoveSelect()
			return
		self.channelMoveIsCopy = not doMove or self.getMutableList() is None
		srcBouquet = self.getRoot()
		bouquets = [b for b in self.collectBouquetFolders(self.bouquet_root) if not (srcBouquet and b[1].toString() == srcBouquet.toString())]
		if bouquets:
			self.moveBouquetSelector = self.session.openWithCallback(self.channelMoveBouquetSelClosed, BouquetSelector, bouquets, self.moveChannelsToBouquet)
		else:
			self.cancelChannelMoveSelect()

	def moveChannelsToBouquet(self, dest):
		mutableDst = self.getMutableList(dest)
		mutableSrc = None if self.channelMoveIsCopy else self.getMutableList()
		if mutableDst is not None and (self.channelMoveIsCopy or mutableSrc is not None):
			for service in self.channelsToMove:
				if not mutableDst.addService(service):
					if mutableSrc is not None:
						mutableSrc.removeService(service)
			mutableDst.flushChanges()
			if mutableSrc is not None:
				mutableSrc.flushChanges()
				restored = False
				for service in self.channelsToMove:
					if service.flags & eServiceReference.isDirectory:
						path = service.getPath()
						start = path.find('FROM BOUQUET "')
						if start != -1:
							name = path[start + 14:].split('"')[0]
							filename = "/etc/enigma2/" + name
							if not os.path.exists(filename) and os.path.exists(filename + ".del"):
								os.rename(filename + ".del", filename)
								restored = True
				if restored:
					eDVBDB.getInstance().reloadBouquets()
			self.servicelist.resetRoot()
		if self.moveBouquetSelector is not None:
			self.moveBouquetSelector.close(True)

	def channelMoveBouquetSelClosed(self, recursive=False):
		self.moveBouquetSelector = None
		self.cancelChannelMoveSelect()

	def doContext(self):
		self.session.openWithCallback(self.exitContext, ChannelContextMenu, self)

	def exitContext(self, close=False):
		entry = self["list"]
		entry.setFontsize()
		entry.setItemsPerPage()
		# entry.setMode("MODE_TV") # disabled because there is something wrong
		# entry.setMode("MODE_TV") automatically sets "hide number marker" to
		# the config.usage.hide_number_markers.value so when we are in "move mode"
		# we need to force display of the markers here after entry.setMode("MODE_TV")
		# has run. If entry.setMode("MODE_TV") were ever removed above,
		# "self.servicelist.setHideNumberMarker(False)" could be moved
		# directly to the "else" clause of "def toggleMoveMode".
		if self.movemode:
			self.servicelist.setHideNumberMarker(False)
		if close:
			self.cancel()


MODE_TV = 0
MODE_RADIO = 1

subservices_tv_ref = eServiceReference(eServiceReference.idDVB, eServiceReference.flagDirectory)
subservices_tv_ref.setPath("FROM BOUQUET \"groupedservices.virtualsubservices.tv\"")

service_types_tv = service_types_tv_ref.toString()
service_types_radio = service_types_radio_ref.toString()

multibouquet_tv_ref = eServiceReference(service_types_tv_ref)
multibouquet_tv_ref.setPath("FROM BOUQUET \"bouquets.tv\" ORDER BY bouquet")

singlebouquet_tv_ref = serviceRefAppendPath(service_types_tv_ref, " FROM BOUQUET \"userbouquet.favourites.tv\" ORDER BY bouquet")

multibouquet_radio_ref = eServiceReference(service_types_radio_ref)
multibouquet_radio_ref.setPath("FROM BOUQUET \"bouquets.radio\" ORDER BY bouquet")

singlebouquet_radio_ref = serviceRefAppendPath(service_types_radio_ref, " FROM BOUQUET \"userbouquet.favourites.radio\" ORDER BY bouquet")


class ChannelSelectionBase(Screen):
	MODE_TV = 0
	MODE_RADIO = 1
	# Nested bouquets must not be named "userbouquet.*": eDVBDB treats every "userbouquet.*" file that is not listed
	# in bouquets.tv / bouquets.radio as unlinked and renames it to "*.del" (or adds it to the top level).
	SUB_BOUQUET_PREFIX = "subbouquet."
	USER_BOUQUET_PREFIX = "userbouquet."

	def __init__(self, session):
		def leftHelp():
			return _("Move to previous marker") if self.servicelist.isVertical() else _("Move to the previous item")

		def rightHelp():
			return _("Move to next marker") if self.servicelist.isVertical() else _("Move to the next item")
		Screen.__init__(self, session)
		self["key_red"] = StaticText(_("All"))
		self["key_green"] = StaticText(_("Satellites"))
		self["key_yellow"] = StaticText(_("Provider"))
		self["key_blue"] = StaticText(_("Favourites"))

		self["list"] = self.createServiceList()
		self.servicelist = self["list"]

		self.numericalTextInput = NumericalTextInput(handleTimeout=False)
		self.numericalTextInput.setUseableChars('1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZ')

		self.servicePathTV = []
		self.servicePathRadio = []
		self.servicePath = []
		self.history = []
		self.rootChanged = False
		self.startRoot = None
		self.selectionNumber = ""
		self.clearNumberSelectionNumberTimer = eTimer()
		self.clearNumberSelectionNumberTimer.callback.append(self.clearNumberSelectionNumber)
		self.protectContextMenu = True

		self.mode = MODE_TV
		self.dopipzap = False
		self.pathChangeDisabled = False
		self.movemode = False
		self.showSatDetails = False

		self["channelSelectBaseActions"] = HelpableNumberActionMap(self, ["ColorActions", "NumberActions", "InputAsciiActions", "ChannelSelectBaseActions"],
			{
				"red": (self.showAllServices, _("Show all available services")),
				"green": (boundFunction(self.showSatellites, changeMode=True), _("Show list of transponders")),
				"yellow": (self.showProviders, _("Show list of providers")),
				"blue": (self.showFavourites, _("Show list of bouquets")),
				"gotAsciiCode": self.keyAsciiCode,
				"keyLeft": self.keyLeft,
				"keyRight": self.keyRight,
				"keyRecord": self.keyRecord,
				"1": self.keyNumberGlobal,
				"2": self.keyNumberGlobal,
				"3": self.keyNumberGlobal,
				"4": self.keyNumberGlobal,
				"5": self.keyNumberGlobal,
				"6": self.keyNumberGlobal,
				"7": self.keyNumberGlobal,
				"8": self.keyNumberGlobal,
				"9": self.keyNumberGlobal,
				"0": self.keyNumber0
			}, -2)
		self["legacyNavigationActions"] = HelpableActionMap(self, ["NavigationActions", "PreviousNextActions"], {
			"pageUp": (self.nextBouquet, _("Move to next bouquet")),
			"previous": (self.prevMarker, _("Move to previous marker")),
			"left": (self.servicelist.goLeft, _("Move up a screen / Move to previous item")),
			"right": (self.servicelist.goRight, _("Move down a screen / Move to next item")),
			"next": (self.nextMarker, _("Move to next marker")),
			"pageDown": (self.prevBouquet, _("Move to previous bouquet"))
		}, prio=0, description=_("Channel Selection Navigation Actions"))
		self["newNavigationActions"] = HelpableActionMap(self, ["NavigationActions"], {
			"pageUp": (self.servicelist.goPageUp, _("Move up a screen")),
			"first": (self.prevBouquet, _("Move to previous bouquet")),
			"left": (self.moveLeft, leftHelp),
			"right": (self.moveRight, rightHelp),
			"last": (self.nextBouquet, _("Move to next bouquet")),
			"pageDown": (self.servicelist.goPageDown, _("Move down a screen"))
		}, prio=0, description=_("Channel Selection Navigation Actions"))
		if "keymap.ntr" in config.usage.keymap.value:
			self["legacyNavigationActions"].setEnabled(False)
			self["newNavigationActions"].setEnabled(False)
			self["neutrinoNavigationActions"] = HelpableActionMap(self, ["NavigationActions", "PreviousNextActions"], {
				"pageUp": (self.servicelist.goPageUp, _("Move up a screen")),
				"previous": (self.prevMarker, _("Move to previous marker")),
				"right": (self.nextBouquet, _("Move to next bouquet")),
				"left": (self.prevBouquet, _("Move to previous bouquet")),
				"next": (self.nextMarker, _("Move to next marker")),
				"pageDown": (self.servicelist.goPageDown, _("Move down a screen"))
			}, prio=0, description=_("Channel Selection Navigation Actions"))
		self.maintitle = _("Channel selection")
		self.modetitle = ""
		self.servicetitle = ""
		self.functiontitle = ""
		self.recallBouquetMode()
		self.instanceInfoBarSubserviceSelection = None

	def createServiceList(self):
		if config.channelSelection.screenStyle.value and config.channelSelection.widgetStyle.value:
			return ServiceList(self)
		return ServiceListLegacy(self)

	def compileTitle(self):
		self.setTitle(f"{self.maintitle}{self.modetitle}{self.functiontitle}{self.servicetitle}")

	def getBouquetNumOffset(self, bouquet):
		if bouquet is None or not config.usage.multibouquet.value:  # The root is None while the channel list is being rebuilt.
			return 0
		offset = 0
		if 'userbouquet.' in bouquet.toCompareString():
			serviceHandler = eServiceCenter.getInstance()
			servicelist = serviceHandler.list(bouquet)
			if not servicelist is None:
				while True:
					serviceIterator = servicelist.getNext()
					if not serviceIterator.valid():  # check if end of list
						break
					number = serviceIterator.getChannelNum()
					if number > 0:
						offset = number - 1
						break
		return offset

	def recallBouquetMode(self):
		if self.mode == MODE_TV:
			self.service_types_ref = service_types_tv_ref
			self.bouquet_root = eServiceReference(multibouquet_tv_ref if config.usage.multibouquet.value else singlebouquet_tv_ref)
		else:
			self.service_types_ref = service_types_radio_ref
			self.bouquet_root = eServiceReference(multibouquet_radio_ref if config.usage.multibouquet.value else singlebouquet_radio_ref)
		self.service_types = self.service_types_ref.toString()
		self.bouquet_rootstr = self.bouquet_root.toString()

	def setTvMode(self):
		self.mode = MODE_TV
		self.servicePath = self.servicePathTV
		self.recallBouquetMode()
		self.modetitle = _(" (TV)")
		self.compileTitle()

	def setRadioMode(self):
		self.mode = MODE_RADIO
		self.servicePath = self.servicePathRadio
		self.recallBouquetMode()
		self.modetitle = _(" (Radio)")
		self.compileTitle()

	def setRoot(self, root, justSet=False):
		if self.startRoot is None:
			self.startRoot = self.getRoot()
		path = root.getPath()
		isBouquet = 'FROM BOUQUET' in path and (root.flags & eServiceReference.isDirectory)
		inBouquetRootList = 'FROM BOUQUET "bouquets.' in path  # FIXME HACK
		if not inBouquetRootList and isBouquet:
			self.servicelist.setMode(ServiceList.MODE_FAVOURITES)
		else:
			self.servicelist.setMode(ServiceList.MODE_NORMAL)
		self.servicelist.setRoot(root, justSet)
		self.rootChanged = True
		self.buildTitleString()

	def getServiceName(self, serviceReference):
		serviceNameTmp = ServiceReference(serviceReference).getServiceName()
		serviceName = serviceNameTmp.replace(_("(TV)") if self.mode == MODE_TV else _("(Radio)"), "").replace("  ", " ").strip()
		print(f"[ChannelSelection] getServiceName DEBUG: Service Name Before='{serviceNameTmp}', After='{serviceName}'.")
		if "bouquets" in serviceName.lower():
			return _("User bouquets")
		if not serviceName:
			servicePath = serviceReference.getPath()
			if "FROM PROVIDERS" in servicePath:
				return _("Providers")
			if "FROM SATELLITES" in servicePath:
				return _("Satellites")
			if "ORDER BY name" in servicePath:
				return _("All Services")
			if self.isSubservices(serviceReference):
				return _("Subservices")
		elif serviceName == "favourites" and not config.usage.multibouquet.value:  # Translate single bouquet favourites
			return _("Bouquets")
		return serviceName

	def buildTitleString(self):
		self.servicetitle = ""
		pathlen = len(self.servicePath)
		if pathlen > 0:
			self.servicetitle = " - %s" % self.getServiceName(self.servicePath[0])
			if pathlen > 1:
				self.servicetitle += '/'
				if pathlen > 2:
					self.servicetitle += '../'
				self.servicetitle += self.getServiceName(self.servicePath[pathlen - 1])
		self.compileTitle()

	def moveTop(self):  # This is used by InfoBarGenerics.
		self.servicelist.goTop()

	def moveUp(self):  # This is used by InfoBarGenerics.
		if self.servicelist.isVertical():
			self.servicelist.goLineUp()
		else:
			self.servicelist.goLeft()

	def moveLeft(self):
		if self.servicelist.isVertical():
			self.prevMarker()
		else:
			self.servicelist.goLeft()

	def moveRight(self):
		if self.servicelist.isVertical():
			self.nextMarker()
		else:
			self.servicelist.goRight()

	def moveDown(self):  # This is used by InfoBarGenerics.
		if self.servicelist.isVertical():
			self.servicelist.goLineDown()
		else:
			self.servicelist.goRight()

	def moveEnd(self):  # This is used by InfoBarGenerics.
		self.servicelist.goBottom()

	def getCurrentMode(self):
		return self.mode

	def setCurrentMode(self, mode):
		if mode != MODE_RADIO:
			mode = MODE_TV
		self.servicePath = self.servicePathRadio if mode == MODE_RADIO else self.servicePathTV
		self.mode = mode
		self.recallBouquetMode()
		self.buildTitleString()
		# modeString = {MODE_RADIO: "Radio", MODE_TV: "TV"}.get(mode)
		# print(f"[ChannelSelection] DEBUG {modeString} Mode selected.")

	def clearPath(self):
		del self.servicePath[:]

	def enterPath(self, ref, justSet=False):
		self.servicePath.append(ref)
		self.setRoot(ref, justSet)

	def enterUserbouquet(self, root, save_root=True):
		self.clearPath()
		self.recallBouquetMode()
		if self.bouquet_root:
			self.enterPath(self.bouquet_root)
		self.enterPath(root)
		if self.isSubservices(root):
			self.enterSubservices()
		self.startRoot = None
		if save_root:
			self.saveRoot()

	def pathUp(self, justSet=False):
		prev = self.servicePath.pop()
		if self.servicePath:
			current = self.servicePath[-1]
			self.setRoot(current, justSet)
			if not justSet:
				self.setCurrentSelection(prev)
		return prev

	def isBasePathEqual(self, ref):
		if len(self.servicePath) > 1 and self.servicePath[0] == ref:
			return True
		return False

	def isPrevPathEqual(self, ref):
		length = len(self.servicePath)
		if length > 1 and self.servicePath[length - 2] == ref:
			return True
		return False

	def preEnterPath(self, refstr):
		return False

	def showAllServices(self):
		if not self.pathChangeDisabled:
			ref = serviceRefAppendPath(self.service_types_ref, "ORDER BY name")
			if not self.preEnterPath(ref.toString()):
				currentRoot = self.getRoot()
				if currentRoot is None or currentRoot != ref:
					self.clearPath()
					self.enterPath(ref)
					playingref = self.session.nav.getCurrentlyPlayingServiceReference()
					if playingref:
						self.setCurrentSelectionAlternative(playingref)

	def showSatellites(self, changeMode=False):
		if not self.pathChangeDisabled:
			ref = serviceRefAppendPath(self.service_types_ref, "FROM SATELLITES ORDER BY satellitePosition")
			if not self.preEnterPath(ref.toString()):
				justSet = False
				prev = None
				if self.isBasePathEqual(ref):
					if self.isPrevPathEqual(ref):
						justSet = True
					prev = self.pathUp(justSet)
				else:
					currentRoot = self.getRoot()
					if currentRoot is None or currentRoot != ref:
						justSet = True
						self.clearPath()
						self.enterPath(ref, True)
					if changeMode and currentRoot and currentRoot == ref:
						self.showSatDetails = not self.showSatDetails
						justSet = True
						self.clearPath()
						self.enterPath(ref, True)
				if justSet:
					addCableAndTerrestrialLater = []
					serviceHandler = eServiceCenter.getInstance()
					servicelist = serviceHandler.list(ref)
					if not servicelist is None:
						while True:
							service = servicelist.getNext()
							if not service.valid():  # Check if end of list.
								break
							unsigned_orbpos = service.getUnsignedData(4) >> 16
							orbpos = service.getData(4) >> 16
							if orbpos < 0:
								orbpos += 3600
							if "FROM PROVIDER" in service.getPath():
								service_type = self.showSatDetails and _("Providers")
							elif (f"flags == {FLAG_SERVICE_NEW_FOUND}") in service.getPath():
								service_type = self.showSatDetails and _("New")
							else:
								service_type = _("Services")
							if service_type:
								if unsigned_orbpos == 0xFFFF:  # Cable.
									service_name = _("Cable")
									addCableAndTerrestrialLater.append((f"{service_name} - {service_type}", service.toString()))
								elif unsigned_orbpos == 0xEEEE:  # Terrestrial.
									service_name = _("Terrestrial")
									addCableAndTerrestrialLater.append((f"{service_name} - {service_type}", service.toString()))
								else:
									try:
										service_name = str(nimmanager.getSatDescription(orbpos))
									except Exception:
										if orbpos > 1800:  # West.
											orbpos = 3600 - orbpos
											h = _("W")
										else:
											h = _("E")
										service_name = f"{orbpos // 10}.{orbpos % 10}{h}"
									service.setName(f"{service_name} - {service_type}")
									self.servicelist.addService(service)
						cur_ref = self.session.nav.getCurrentlyPlayingServiceReference()
						self.servicelist.sort()
						if cur_ref:
							# pos = self.service_types.rfind(":")  # DEBUG NOTE: This doesn't appear to be used.
							ref = eServiceReference(self.service_types_ref)
							path = '(channelID == %08x%04x%04x) && %s ORDER BY name' % (
								cur_ref.getUnsignedData(4),  # NAMESPACE
								cur_ref.getUnsignedData(2),  # TSID
								cur_ref.getUnsignedData(3),  # ONID
								self.service_types_ref.getPath())
							ref.setPath(path)
							ref.setName(_("Current transponder"))
							self.servicelist.addService(ref, beforeCurrent=True)
							if self.getSubservices():  # Add subservices selection if available.
								ref = eServiceReference(subservices_tv_ref)
								ref.setName(self.getServiceName(ref))
								self.servicelist.addService(ref, beforeCurrent=True)
						for (service_name, service_ref) in addCableAndTerrestrialLater:
							ref = eServiceReference(service_ref)
							ref.setName(service_name)
							self.servicelist.addService(ref, beforeCurrent=True)
						self.servicelist.fillFinished()
						if prev is not None:
							self.setCurrentSelection(prev)
						elif cur_ref:
							op = cur_ref.getUnsignedData(4)
							if op >= 0xffff:
								hop = op >> 16
								if op >= 0x10000000 and (op & 0xffff):
									op &= 0xffff0000
								path = f"(satellitePosition == {hop}) && {self.service_types_ref.getPath()} ORDER BY name"
								ref = eServiceReference(eServiceReference.idDVB, eServiceReference.flagDirectory, path)
								ref.setUnsignedData(4, op)
								self.setCurrentSelectionAlternative(ref)

	def showProviders(self):
		if not self.pathChangeDisabled:
			ref = serviceRefAppendPath(self.service_types_ref, " FROM PROVIDERS ORDER BY name")
			if not self.preEnterPath(ref.toString()):
				if self.isBasePathEqual(ref):
					self.pathUp()
				else:
					currentRoot = self.getRoot()
					if currentRoot is None or currentRoot != ref:
						self.clearPath()
						self.enterPath(ref)
						service = self.session.nav.getCurrentService()
						if service:
							info = service.info()
							if info:
								provider = info.getInfoString(iServiceInformation.sProvider)
								ref = eServiceReference(eServiceReference.idDVB, eServiceReference.flagDirectory)
								ref.setPath("(provider == \"%s\") && %s ORDER BY name" % (provider, self.service_types_ref.getPath()))
								ref.setName(provider)
								self.setCurrentSelectionAlternative(ref)

	def changeBouquet(self, direction):
		if not self.pathChangeDisabled:
			if len(self.servicePath) > 1:
				#when enter satellite root list we must do some magic stuff..
				ref = serviceRefAppendPath(self.service_types_ref, " FROM SATELLITES ORDER BY satellitePosition")
				if self.isBasePathEqual(ref):
					self.showSatellites()
					start = self.getCurrentSelection()
				else:
					start = self.pathUp()
				ref = None
				if not (start and start.flags & eServiceReference.isInvisible):  # An invisible bouquet is not in the list, so it is not selected now.
					if direction < 0:
						self.moveUp()
					else:
						self.moveDown()
					ref = self.getCurrentSelection()
				if start and not (ref and ref.flags & eServiceReference.isDirectory and not ref.flags & eServiceReference.isGroup):
					# Inside a bouquet the neighbours of a sub-bouquet are mostly services, so go to the next sub-bouquet.
					ref = self.getNextSubBouquet(start, direction)
					self.setCurrentSelection(ref)
				if ref and ref.flags & (eServiceReference.isDirectory | eServiceReference.isGroup):  # Never enter a service.
					self.enterPath(ref)
				if not self.getMutableList() or Components.ParentalControl.parentalControl.isServicePlayable(ref, self.changeBouquetParentalControlCallback, self.session):
					self.changeBouquetParentalControlCallback(ref)

	def changeBouquetParentalControlCallback(self, ref):
		self.enterPath(ref)
		self.revertMode = None
		if config.usage.changebouquet_set_history.value and self.shown:
			live_ref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
			pip_ref = hasattr(self.session, "pip") and self.session.pip.getCurrentService()
			dopipzap = hasattr(self, "dopipzap") and self.dopipzap
			if live_ref and not pip_ref and not dopipzap:
				if live_ref and self.servicelist.setCurrent(live_ref, adjust=False) is None:
					return
			elif live_ref and pip_ref and not dopipzap:
				if live_ref and self.servicelist.setCurrent(live_ref, adjust=False) is None:
					return
			elif dopipzap:
				if pip_ref and self.servicelist.setCurrent(pip_ref, adjust=False) is None:
					return
				elif live_ref and self.servicelist.setCurrent(live_ref, adjust=False) is None:
					return
			root = self.getRoot()
			prev = None
			for path in self.history:
				if len(path) > 2 and path[1] == root:
					prev = path[2]
			if prev is not None:
				self.setCurrentSelection(prev)

	def getNextSubBouquet(self, ref, direction):
		# Search the content instead of moving the selection line by line, each move updates the whole screen.
		# The list does not show invisible bouquets, so only ref itself can be one of them.
		serviceList = eServiceCenter.getInstance().list(self.getRoot())
		subBouquets = [x for x in (serviceList and serviceList.getContent("R")) or [] if x.flags & eServiceReference.isDirectory and not x.flags & eServiceReference.isGroup and (x == ref or not x.flags & eServiceReference.isInvisible)]
		if ref in subBouquets:
			return subBouquets[(subBouquets.index(ref) + (-1 if direction < 0 else 1)) % len(subBouquets)]
		return ref

	def inBouquet(self):
		if self.servicePath and self.servicePath[0] == self.bouquet_root:
			return True
		return False

	def atBegin(self):
		return self.servicelist.atBegin()

	def atEnd(self):
		return self.servicelist.atEnd()

	def nextBouquet(self):
		if self.shown and config.usage.oldstyle_channel_select_controls.value:
			self.servicelist.instance.moveSelection(self.servicelist.instance.pageUp)
		elif "reverseB" in config.usage.servicelist_cursor_behavior.value:
			self.changeBouquet(-1)
		else:
			self.changeBouquet(+1)

	def prevBouquet(self):
		if self.shown and config.usage.oldstyle_channel_select_controls.value:
			self.servicelist.instance.moveSelection(self.servicelist.instance.pageDown)
		elif "reverseB" in config.usage.servicelist_cursor_behavior.value:
			self.changeBouquet(+1)
		else:
			self.changeBouquet(-1)

	def keyLeft(self):
		if config.usage.oldstyle_channel_select_controls.value:
			self.changeBouquet(-1)
		else:
			self.servicelist.goLeft()

	def keyRight(self):
		if config.usage.oldstyle_channel_select_controls.value:
			self.changeBouquet(+1)
		else:
			self.servicelist.goRight()

	def keyRecord(self):
		ref = self.getCurrentSelection()
		if ref and not (ref.flags & (eServiceReference.isMarker | eServiceReference.isDirectory)):
			Screens.InfoBar.InfoBar.instance.instantRecord(serviceRef=ref)

	def showFavourites(self):
		if not self.pathChangeDisabled:
			if not self.preEnterPath(self.bouquet_root.toString()):
				if self.isBasePathEqual(self.bouquet_root):
					self.pathUp()
				else:
					currentRoot = self.getRoot()
					if currentRoot is None or currentRoot != self.bouquet_root:
						self.clearPath()
						self.enterPath(self.bouquet_root)
						if not config.usage.multibouquet.value:
							playingref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
							if playingref:
								self.setCurrentSelectionAlternative(playingref)

	def keyNumber0(self, number):
		if self.selectionNumber:
			self.keyNumberGlobal(number)
		elif len(self.servicePath) > 1:
			self.keyGoUp()
		else:
			return False

	def keyNumberGlobal(self, number):
		if self.isBasePathEqual(self.bouquet_root):
			if hasattr(self, "editMode") and self.editMode:
				if number == 2:
					self.renameEntry()
				if number == 6:
					self.toggleMoveMode(select=True)
				if number == 8:
					self.removeCurrentEntry(bouquet=False)
			else:
				self.numberSelectionActions(number)
		else:
			current_root = self.getRoot()
			if current_root and 'FROM BOUQUET "bouquets.' in current_root.getPath():
				if hasattr(self, "editMode") and self.editMode:
					if number == 2:
						self.renameEntry()
					if number == 6:
						self.toggleMoveMode(select=True)
					if number == 8:
						self.removeCurrentEntry(bouquet=True)
				else:
					self.numberSelectionActions(number)
			else:
				unichar = self.numericalTextInput.getKey(number)
				if len(unichar) == 1:
					self.servicelist.moveToChar(unichar[0])

	def numberSelectionActions(self, number):
		if not (hasattr(self, "movemode") and self.movemode):
			if len(self.selectionNumber) > 4:
				self.clearNumberSelectionNumber()
			self.selectionNumber = self.selectionNumber + str(number)
			ref, bouquet = Screens.InfoBar.InfoBar.instance.searchNumber(int(self.selectionNumber), bouquet=self.getRoot())
			if ref:
				if not ref.flags & eServiceReference.isMarker:
					self.enterUserbouquet(bouquet, save_root=False)
					self.setCurrentSelection(ref)
				self.clearNumberSelectionNumberTimer.start(1000, True)
			else:
				self.clearNumberSelectionNumber()

	def clearNumberSelectionNumber(self):
		self.clearNumberSelectionNumberTimer.stop()
		self.selectionNumber = ""

	def keyAsciiCode(self):
		unichar = chr(getPrevAsciiCode())
		if len(unichar) == 1:
			self.servicelist.moveToChar(unichar[0])

	def getRoot(self):
		return self.servicelist.getRoot()

	def getCurrentSelection(self):
		return self.servicelist.getCurrent()

	def setCurrentSelection(self, service):
		if service:
			self.servicelist.setCurrent(service, adjust=False)

	def setCurrentSelectionAlternative(self, ref):
		if self.bouquet_mark_edit == EDIT_ALTERNATIVES and not (ref.flags & eServiceReference.isDirectory):
			for markedService in self.servicelist.getMarked():
				markedService = eServiceReference(markedService)
				self.setCurrentSelection(markedService)
				if markedService == self.getCurrentSelection():
					return
		self.setCurrentSelection(ref)

	def getBouquetFilename(self, ref):
		match = search(r"FROM BOUQUET \"([^\"]+)\"", ref.getPath()) if ref else None
		return match.group(1) if match else None

	def isUserBouquetRef(self, ref):
		filename = self.getBouquetFilename(ref)
		return bool(filename and filename.startswith((self.USER_BOUQUET_PREFIX, self.SUB_BOUQUET_PREFIX)))

	def getBouquetList(self, recursive=False, includeRoot=False):
		# The default (top level only) is used by the EPG and the info bar, recursive=True adds the
		# sub-bouquets as "Parent > Child" entries for the bouquet selectors of the context menu.
		bouquets = []
		if self.isSubservices():
			bouquets.append((self.getServiceName(subservices_tv_ref), subservices_tv_ref))
		serviceHandler = eServiceCenter.getInstance()
		if config.usage.multibouquet.value:
			if includeRoot:
				info = serviceHandler.info(self.bouquet_root)
				if info:
					bouquets.append((info.getName(self.bouquet_root).strip() or _("Bouquets"), self.bouquet_root))  # bouquets.tv often has an empty #NAME.
			list = serviceHandler.list(self.bouquet_root)
			if list:
				visited = set()
				while True:
					s = list.getNext()
					if not s.valid():
						break
					if s.flags & eServiceReference.isDirectory and not s.flags & eServiceReference.isInvisible:
						info = serviceHandler.info(s)
						if info:
							bouquets.append((info.getName(s), s))
							if recursive:
								visited.add(self.getBouquetFilename(s))
								bouquets.extend(self.getSubBouquetList(s, info.getName(s), visited))
				return bouquets
		else:
			info = serviceHandler.info(self.bouquet_root)
			if info:
				bouquets.append((info.getName(self.bouquet_root), self.bouquet_root))
			return bouquets
		return None

	def getSubBouquetList(self, bouquet, prefix, visited):
		bouquets = []
		serviceHandler = eServiceCenter.getInstance()
		serviceList = serviceHandler.list(bouquet)
		for ref in (serviceList and serviceList.getContent("R")) or []:
			if ref.flags & eServiceReference.isDirectory and not ref.flags & (eServiceReference.isInvisible | eServiceReference.isGroup) and self.isUserBouquetRef(ref):
				filename = self.getBouquetFilename(ref)
				info = serviceHandler.info(ref)
				if info and filename not in visited:  # The visited check also protects against bouquets that contain each other.
					visited.add(filename)
					name = f"{prefix} > {info.getName(ref)}"
					bouquets.append((name, ref))
					bouquets.extend(self.getSubBouquetList(ref, name, visited))
		return bouquets

	def keyGoUp(self):
		if len(self.servicePath) > 1:
			if self.isBasePathEqual(self.bouquet_root):
				self.showFavourites()
			else:
				ref = serviceRefAppendPath(self.service_types_ref, " FROM SATELLITES ORDER BY satellitePosition")
				if self.isBasePathEqual(ref):
					self.showSatellites()
				else:
					ref = serviceRefAppendPath(self.service_types_ref, " FROM PROVIDERS ORDER BY name")
					if self.isBasePathEqual(ref):
						self.showProviders()
					else:
						self.showAllServices()

	def nextMarker(self):
		self.servicelist.moveToNextMarker()

	def prevMarker(self):
		self.servicelist.moveToPrevMarker()

	def gotoCurrentServiceOrProvider(self, ref):
		if _("Providers") in ref.getName():
			service = self.session.nav.getCurrentService()
			if service:
				info = service.info()
				if info:
					provider = info.getInfoString(iServiceInformation.sProvider)
					op = self.session.nav.getCurrentlyPlayingServiceOrGroup().getUnsignedData(4) >> 16
					ref = eServiceReference(eServiceReference.idDVB, eServiceReference.flagDirectory)
					ref.setPath("(provider == \"%s\") && (satellitePosition == %d) && %s ORDER BY name" % (provider, op, self.service_types_ref.getPath()))
					ref.setName(provider)
					self.servicelist.setCurrent(eServiceReference(ref))
		elif not self.isBasePathEqual(self.bouquet_root) or self.bouquet_mark_edit == EDIT_ALTERNATIVES or (self.startRoot and self.startRoot != ref):
			playingref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
			if playingref:
				self.setCurrentSelectionAlternative(playingref)

	def enterSubservices(self, service=None, subservices=[]):
		subservices = subservices or self.getSubservices(service)
		if subservices:
			self.clearPath()
			self.enterPath(subservices_tv_ref)
			self.fillVirtualSubservices(service, subservices)

	def getSubservices(self, service=None):
		if not service:
			service = self.session.nav.getCurrentlyPlayingServiceReference()
		if self.instanceInfoBarSubserviceSelection is None:
			from Screens.InfoBarGenerics import instanceInfoBarSubserviceSelection  # This must be here as the class won't be initialized at module load time.
			self.instanceInfoBarSubserviceSelection = instanceInfoBarSubserviceSelection
		if self.instanceInfoBarSubserviceSelection:
			subserviceGroups = self.instanceInfoBarSubserviceSelection.getSubserviceGroups()
			if subserviceGroups and service:
				refstr = service.toCompareString()
				if "%3a" in refstr:
					refstr = service.toString()
				ref_in_subservices_group = [x for x in subserviceGroups if refstr in x]
				if ref_in_subservices_group:
					return ref_in_subservices_group[0]
		return []

	def fillVirtualSubservices(self, service=None, subservices=[]):
		self.servicelist.setMode(ServiceList.MODE_NORMAL)  # No numbers
		for subservice in subservices or self.getSubservices(service):
			self.servicelist.addService(eServiceReference(subservice))
		# self.servicelist.sort()
		self.setCurrentSelection(service or self.session.nav.getCurrentlyPlayingServiceReference())

	def isSubservices(self, path=None):
		return subservices_tv_ref == (path or self.getRoot() or eServiceReference())

	def getMutableList(self, root=eServiceReference()):  # Override for subservices
		# ChannelContextMenu.inBouquet = True --> Wrong menu
		if self.isSubservices():
			return None
		return ChannelSelectionEdit.getMutableList(self, root)


HISTORYSIZE = 20

#config for lastservice
config.tv = ConfigSubsection()
config.tv.lastservice = ConfigText()
config.tv.lastroot = ConfigText()
config.radio = ConfigSubsection()
config.radio.lastservice = ConfigText()
config.radio.lastroot = ConfigText()
config.servicelist = ConfigSubsection()
config.servicelist.lastmode = ConfigText(default="tv")
config.servicelist.startupservice = ConfigText()
config.servicelist.startupservice_onstandby = ConfigYesNo(default=False)
config.servicelist.startuproot = ConfigText()
config.servicelist.startupmode = ConfigText(default="tv")


class ChannelSelection(ChannelSelectionBase, ChannelSelectionEdit, ChannelSelectionEPG, SelectionEventInfo):
	instance = None

	def __init__(self, session):
		ChannelSelectionBase.__init__(self, session)
		if config.channelSelection.screenStyle.value:
			self.skinName = [config.channelSelection.screenStyle.value]
		self.channelListSkinNames = self.skinName
		self["DabImage"] = Pixmap()
		self["DabImage"].hide()
		self.ignoreWidgets.append("DabImage")
		self.onExecBegin.append(self.updateRadioListSkin)
		ChannelSelectionEdit.__init__(self)
		ChannelSelectionEPG.__init__(self)
		SelectionEventInfo.__init__(self)

		self["actions"] = ActionMap(["OkCancelActions", "TvRadioActions"],
			{
				"cancel": self.cancel,
				"ok": self.channelSelected,
				"keyRadio": self.doRadioButton,
				"keyTV": self.doTVButton,
				"toggleTvRadio": self.toggleTVRadio,
			})

		self.__event_tracker = ServiceEventTracker(screen=self, eventmap={
				iPlayableService.evStart: self.__evServiceStart,
				iPlayableService.evEnd: self.__evServiceEnd
			})

		if not ChannelSelection.instance:  # Use only the first instance of ChannelSelection
			ChannelSelection.instance = self

		self.startServiceRef = None
		self.history_tv = []
		self.history_radio = []
		self.history = self.history_tv
		self.history_pos = 0
		self.delhistpoint = None
		self.historyZapOptions = (None, True)
		self.pipHistory = None

		if config.servicelist.startupservice.value and config.servicelist.startuproot.value:
			config.servicelist.lastmode.value = config.servicelist.startupmode.value
			if config.servicelist.lastmode.value == "tv":
				config.tv.lastservice.value = config.servicelist.startupservice.value
				config.tv.lastroot.value = config.servicelist.startuproot.value
			elif config.servicelist.lastmode.value == "radio":
				config.radio.lastservice.value = config.servicelist.startupservice.value
				config.radio.lastroot.value = config.servicelist.startuproot.value

		self.lastservice = config.tv.lastservice
		self.lastroot = config.tv.lastroot
		self.revertMode = None
		config.usage.multibouquet.addNotifier(self.multibouquet_config_changed)
		self.new_service_played = False
		self.dopipzap = False
		self.onExecBegin.append(self.asciiOn)
		self.mainScreenMode = None
		self.mainScreenRoot = None

		self.lastChannelRootTimer = eTimer()
		self.lastChannelRootTimer.callback.append(self.__onCreate)
		self.lastChannelRootTimer.start(100, True)
		self.pipzaptimer = eTimer()
		self.session.onShutdown.append(self.close)

	def __del__(self):
		self.session.onShutdown.remove(self.close)

	def asciiOn(self):
		rcinput = eRCInput.getInstance()
		rcinput.setKeyboardMode(rcinput.kmAscii)

	def asciiOff(self):
		rcinput = eRCInput.getInstance()
		rcinput.setKeyboardMode(rcinput.kmNone)

	def multibouquet_config_changed(self, val):
		self.recallBouquetMode()

	def __evServiceStart(self):
		if self.dopipzap and hasattr(self.session, 'pip'):
			self.servicelist.setPlayableIgnoreService(self.session.pip.getCurrentService() or eServiceReference())
		else:
			# self.servicelist.setPlayableIgnoreService(self.session.nav.getCurrentServiceReferenceOriginal() or eServiceReference())
			service = self.session.nav.getCurrentService()
			if service:
				info = service.info()
				if info:
					refstr = info.getInfoString(iServiceInformation.sServiceref)
					refstr, isStreamRelay = getStreamRelayRef(refstr)
					ref = eServiceReference(refstr)
					if isStreamRelay:
						if not [timer for timer in self.session.nav.RecordTimer.timer_list if timer.state == 2 and refstr == timer.service_ref]:
							ref.setAlternativeUrl(refstr, True)
					self.servicelist.setPlayableIgnoreService(ref)
		if self.execing:
			self.updateRadioListSkin()

	def __evServiceEnd(self):
		self.servicelist.setPlayableIgnoreService(eServiceReference())

	def setMode(self):
		self.rootChanged = True
		self.restoreRoot()
		lastservice = eServiceReference(self.lastservice.value)
		if lastservice.valid():
			if self.isSubservices():
				self.enterSubservices(lastservice)
			self.setCurrentSelection(lastservice)
			ref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
			if ref and Components.ParentalControl.parentalControl.isProtected(ref):
				if self.getCurrentSelection() and self.getCurrentSelection() != ref:
					self.setCurrentSelection(ref)
		if self.execing:
			self.updateRadioListSkin()

	def updateRadioListSkin(self):
		if self is not ChannelSelection.instance:
			return
		skinNames = self.channelListSkinNames
		if self.mode == MODE_RADIO and config.usage.e1like_radio_mode.value:
			reference = self.session.nav.getCurrentlyPlayingServiceReference()
			if reference and reference.type == eServiceReference.idServiceDAB and findSkinScreen("ChannelSelectionRadioDABList"):
				skinNames = ["ChannelSelectionRadioDABList", *skinNames]
			elif config.skin.primary_skin.value == EMERGENCY_SKIN and findSkinScreen("ChannelSelectionRadioList"):
				skinNames = ["ChannelSelectionRadioList", *skinNames]
		if self.skinName != skinNames:
			self.reloadChannelListSkin(skinNames, borderless=skinNames != self.channelListSkinNames)

	def doTVButton(self):
		if self.mode == MODE_TV:
			self.channelSelected(doClose=False)
		else:
			self.setModeTv()
		lastservice = eServiceReference(self.lastservice.value)
		service = self.getCurrentSelection()
		if config.ParentalControl.servicepinactive.value:
			if not parentalControl.filesOpened:
				parentalControl.open()  # Hide the protected services. This can be the selected service as well.
			if service != lastservice and parentalControl.getProtectionLevel(lastservice.toCompareString()) != -1:
				service = lastservice  # It was already hidden, so it could not be selected.

	def setModeTv(self):
		if self.revertMode is None:
			self.revertMode = self.mode
		self.history = self.history_tv
		self.lastservice = config.tv.lastservice
		self.lastroot = config.tv.lastroot
		config.servicelist.lastmode.value = "tv"
		self.setTvMode()
		self.setMode()

	def doRadioButton(self):
		if self.mode == MODE_RADIO:
			self.channelSelected(doClose=False)
		else:
			self.setModeRadio()

	def setModeRadio(self):
		if self.revertMode is None:
			self.revertMode = self.mode
		if config.usage.e1like_radio_mode.value:
			self.history = self.history_radio
			self.lastservice = config.radio.lastservice
			self.lastroot = config.radio.lastroot
			config.servicelist.lastmode.value = "radio"
			self.setRadioMode()
			self.setMode()

	def toggleTVRadio(self):
		if self.mode == MODE_TV:
			self.doRadioButton()
		else:
			self.doTVButton()

	def __onCreate(self):
		if config.usage.e1like_radio_mode.value:
			if config.servicelist.lastmode.value == "tv":
				self.setModeTv()
			else:
				self.setModeRadio()
		else:
			self.setModeTv()

		standbyScreen = None
		doPlay = False
		if self == ChannelSelection.instance and Screens.Standby.inStandby:  # Find Standby screen if already inStandby.
			for screen in self.session.allDialogs:
				if screen.__class__.__name__ == "Standby":
					standbyScreen = screen
					break

		if lastservice.valid():
			if standbyScreen:
				standbyScreen.prev_running_service = lastservice  # Save the last service in Standby screen.
				standbyScreen.correctChannelNumber = True
			elif self == ChannelSelection.instance:
				doPlay = True  # Do real playback only for the first instance and only if not in Standby

			if self.isSubservices():
				self.zap(ref=lastservice, doPlay=doPlay)
				self.enterSubservices()
			else:
				self.zap(ref=service, doPlay=doPlay)

	def getStartupService(self, service):
		# Due timers can reserve the tuners before ChannelSelection is created.
		# Keep their reservations and share a recording's transponder if the
		# requested startup service is no longer playable. Do not delay timers.
		if service.type != eServiceReference.idDVB or (service.getPath() and not service.flags & eServiceReference.isGroup):
			return service
		recordings = [timer for timer in self.session.nav.RecordTimer.timer_list
			if not timer.disabled and not timer.justplay and not timer.failed
			and timer.state in (timer.StatePrepared, timer.StateRunning) and timer.record_service]
		if recordings:
			serviceHandler = eServiceCenter.getInstance()
			ignoreService = eServiceReference()
			info = serviceHandler.info(service)
			if info and not info.isPlayable(service, ignoreService):
				for timer in recordings:
					recordingService = timer.service_ref.ref
					if recordingService.type != eServiceReference.idDVB or (recordingService.getPath() and not recordingService.flags & eServiceReference.isGroup):
						continue
					info = serviceHandler.info(recordingService)
					if info and info.isPlayable(recordingService, ignoreService):
						print(f"[ChannelSelection] Startup service '{service.toString()}' unavailable during recording, using '{recordingService.toString()}'.")
						return recordingService
		return service

	def channelSelected(self, doClose=True):
		ref = self.getCurrentSelection()
		if ref.type == -1:
			return
		playingref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
		if config.usage.channelselection_preview.value and (playingref is None or self.getCurrentSelection() != playingref):
			doClose = False
		if not self.startServiceRef and not doClose:
			self.startServiceRef = playingref
		if self.channelMoveSelectMode:
			self.toggleChannelMoveMark()
		elif self.movemode and (self.isBasePathEqual(self.bouquet_root) or self.isUserBouquetRef(ref)):
			self.toggleMoveMarked()
		elif (ref.flags & eServiceReference.flagDirectory) == eServiceReference.flagDirectory:
			if self.isSubservices(ref):
				self.enterSubservices()
			elif Components.ParentalControl.parentalControl.isServicePlayable(ref, boundFunction(self.bouquetParentalControlCallback, self.servicePath[:]), self.session):
				self.enterPath(ref)
				self.gotoCurrentServiceOrProvider(ref)
				self.revertMode = None
		elif self.bouquet_mark_edit != OFF:
			if not (self.bouquet_mark_edit == EDIT_ALTERNATIVES and ref.flags & eServiceReference.isGroup):
				self.doMark()
		elif not ref.flags & eServiceReference.isMarker:
			root = self.getRoot()
			if not root or not (root.flags & eServiceReference.isGroup):
				self.zap(enable_pipzap=doClose, preview_zap=not doClose)
				self.asciiOff()
				if doClose:
					if self.dopipzap:
						self.zapBack()
					self.startServiceRef = None
					self.startRoot = None
					self.correctChannelNumber()
					self.movemode and self.toggleMoveMode()
					self.editMode = False
					self.protectContextMenu = True
					self.close(ref)

	def bouquetParentalControlCallback(self, servicePath, ref, forceRestart=False):  # 'forceRestart' is used in ParentalControl
		self.servicePath[:] = servicePath  # The PIN check reloads the list (restoreRoot), go back to the path the bouquet was selected from.
		self.enterPath(ref)
		self.gotoCurrentServiceOrProvider(ref)
		self.revertMode = None

	def togglePipzap(self):
		assert (self.session.pip)
		if self.dopipzap:
			# Mark PiP as inactive and effectively deactivate pipzap
			self.hidePipzapMessage()
			self.dopipzap = False

			# Disable PiP if not playing a service
			if self.session.pip.pipservice is None:
				self.session.pipshown = False
				del self.session.pip
			self.__evServiceStart()
			# Move to playing service
			lastservice = eServiceReference(self.lastservice.value)
			ref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
			if ref and Components.ParentalControl.parentalControl.isProtected(ref):
				lastservice = ref
			if lastservice.valid() and self.getCurrentSelection() != lastservice:
				self.setCurrentSelection(lastservice)
				if self.getCurrentSelection() != lastservice:
					self.servicelist.setCurrent(lastservice)

			self.modetitle = _(" (TV)")
		else:
			# Mark PiP as active and effectively active pipzap
			self.showPipzapMessage()
			self.dopipzap = True
			self.__evServiceStart()
			# Move to service playing in pip.
			self.setCurrentSelection(self.session.pip.getCurrentService())
			self.modetitle = _(" (PiP)")
		self.buildTitleString()

	def showPipzapMessage(self):
		time = config.usage.infobar_timeout.index
		if time:
			self.pipzaptimer.callback.append(self.hidePipzapMessage)
			self.pipzaptimer.startLongTimer(time)
		self.session.pip.active()

	def hidePipzapMessage(self):
		if self.pipzaptimer.isActive():
			self.pipzaptimer.callback.remove(self.hidePipzapMessage)
			self.pipzaptimer.stop()
		self.session.pip.inactive()

	#called from infoBar and channelSelected
	def zap(self, enable_pipzap=False, preview_zap=False, checkParentalControl=True, ref=None, doPlay=True):
		pipHistory, self.pipHistory = self.pipHistory, None
		nref = ref if ref is not None else self.getCurrentSelection()
		# IPTV may have zero DVB identifiers; valid() only rejects idInvalid.
		if nref is None or not nref.valid():
			print("[ChannelSelection] Ignore zap without a valid service reference.")
			return
		self.curRoot = self.startRoot
		ref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
		if enable_pipzap and self.dopipzap:
			self.retryServicePlayTimer = None  # This request replaces a delayed one.
			ref = self.session.pip.getCurrentService()
			if ref is None or ref != nref:
				pipReference = weakrefRef(self.session.pip)

				def repeatZap(ref, forceRestart=False):
					pip = pipReference()
					if pip is not None and self.dopipzap and getattr(self.session, "pip", None) is pip:
						self.zapWithPipHistory(pipHistory, enable_pipzap=True, checkParentalControl=False, ref=ref)

				pipref = self.session.pip.resolveAlternatePipService(nref)
				if pipref and (not checkParentalControl or parentalControl.isServicePlayable(nref, repeatZap, groupService=pipref)):
					zap_res = self.session.pip.playService(pipref, checkParentalControl=False)
					if zap_res == 1:
						self.__evServiceStart()
						self.showPipzapMessage()
						self.addPipToHistory(pipHistory)
					elif zap_res == 2:
						self.retryServicePlayTimer = eTimer()
						self.retryServicePlayTimer.callback.append(boundFunction(repeatZap, pipref))
						self.retryServicePlayTimer.start(config.misc.softcam_streamrelay_delay.value, True)
				else:
					self.setStartRoot(self.curRoot)
					self.setCurrentSelection(ref)
			else:
				self.addPipToHistory(pipHistory)
		elif ref is None or ref != nref:
			Screens.InfoBar.InfoBar.instance.checkTimeshiftRunning(boundFunction(self.zapCheckTimeshiftCallback, enable_pipzap, preview_zap, nref, doPlay))
		elif not preview_zap:
			self.lastroot.value = ""  # force save root.
			self.saveRoot()
			self.saveChannel(nref)
			config.servicelist.lastmode.save()
			self.setCurrentSelection(nref)
			if self.startServiceRef is None or nref != self.startServiceRef:
				self.addToHistory(nref)
			self.rootChanged = False
			self.revertMode = None

	# Ask for the PIN before anything is changed or saved. In preview mode the PIN dialog opens on top of the
	# channel list. In all other cases it is a notification, and the list goes back to the current service.
	#
	def waitForPin(self, nref, preview_zap, groupServices):
		if parentalControl.isServicePlayable(nref, boundFunction(self.zapAfterPin, preview_zap, self.mode, self.servicePath[:]), self.session if preview_zap else None, groupServices[1]):
			return False
		if not preview_zap:
			self.restoreMode()
			self.restoreRoot()
			self.setCurrentSelection(self.session.nav.getCurrentlyPlayingServiceOrGroup() or eServiceReference(self.lastservice.value))
		return True

	def zapAfterPin(self, preview_zap, mode, servicePath, ref, forceRestart=False):  # 'forceRestart' is used in ParentalControl.
		if self.mode != mode:
			if mode == MODE_TV:
				self.setModeTv()
			else:
				self.setModeRadio(force=True)
		self.servicePath[:] = servicePath  # The PIN check reloads the list (restoreRoot), go back to the path the service was selected from.
		self.setRoot(servicePath[-1])
		self.selectAndZap(ref, preview_zap=preview_zap, checkParentalControl=False)
		if not preview_zap:
			self.startRoot = None

	def selectAndZap(self, ref, **options):
		self.setCurrentSelection(ref)
		if self.getCurrentSelection() != ref:  # A hidden service is not in the list, do not zap to the entry that is selected instead.
			options["ref"] = ref
		self.zapWithPipHistory(self.servicePath + [ref], **options)

	# Plugins replace zap(), setHistoryPath() and playService() with functions that don't know new parameters. So the
	# next three functions pass additional values as attributes, which are only valid for this call:
	# - pipHistory: This path is added to the history when the PiP plays the service.
	# - historyZapOptions: See setHistoryPath().
	# - groupServices: The service of a group (alternatives) that was checked is played, even if another one is available now.
	#
	def zapWithPipHistory(self, path, **options):
		self.pipHistory = path
		try:
			self.zap(**options)
		finally:
			self.pipHistory = None

	def zapToHistory(self, *args, oldState=None, checkParentalControl=True):
		self.historyZapOptions = (oldState, checkParentalControl)
		try:
			self.setHistoryPath(*args)
		finally:
			self.historyZapOptions = (None, True)

	def playCheckedService(self, ref, checkParentalControl, groupServices):
		self.session.nav.groupServices = groupServices
		try:
			self.session.nav.playService(ref, checkParentalControl=checkParentalControl)
		finally:
			self.session.nav.groupServices = None

	def zapCheckTimeshiftCallback(self, enable_pipzap, preview_zap, nref, doPlay, answer, checkParentalControl=True):
		checkPin = answer and doPlay and checkParentalControl
		groupServices = self.session.nav.getGroupService(nref) if checkPin else None
		if checkPin and self.waitForPin(nref, preview_zap and self.execing, groupServices):
			pass  # This can change while the time shift question is open, for example if another service of a group is going to be played now.
		if answer:
			self.new_service_played = True
			if doPlay:
				self.session.nav.playService(nref, adjust=preview_zap and [0, self.session] or True)
			if not preview_zap:
				self.saveRoot()
				self.saveChannel(nref)
				config.servicelist.lastmode.save()
				if self.startServiceRef is None or nref != self.startServiceRef:
					self.addToHistory(nref)
				if self.dopipzap:
					self.session.pip.servicePath = self.getCurrentServicePath()
					self.setCurrentSelection(self.session.pip.getCurrentService())
				else:
					self.mainScreenMode = config.servicelist.lastmode.value
					self.mainScreenRoot = self.getRoot()
				self.revertMode = None
			else:
				RemovePopup("Parental control")
				self.setCurrentSelection(nref)
		elif not self.dopipzap:
			self.setStartRoot(self.curRoot)
			self.setCurrentSelection(self.session.nav.getCurrentlyPlayingServiceOrGroup())
		if not preview_zap:
			self.hide()

	def newServicePlayed(self):
		ret = self.new_service_played
		self.new_service_played = False
		return ret

	def addToHistory(self, ref):
		if self.delhistpoint is not None:
			x = self.delhistpoint
			while x <= len(self.history) - 1:
				del self.history[x]
		self.delhistpoint = None
		if self.servicePath is not None:
			tmp = self.servicePath[:]
			tmp.append(ref)
			self.history.append(tmp)
			hlen = len(self.history)
			x = 0
			while x < hlen - 1:
				if self.history[x][-1] == ref and not self.isSubservices() or self.isSubservices(self.history[x][0]):
					del self.history[x]  # TODO This deletion is wrong
					hlen -= 1
				else:
					x += 1
			if hlen > HISTORYSIZE:
				del self.history[0]
				hlen -= 1
			self.history_pos = hlen - 1


	def addPipToHistory(self, path):  # After a PIN dialog or a delay the list can already show another bouquet.
		if path:
			servicePath = self.servicePath[:]
			self.servicePath[:] = path[:-1]
			self.addToHistory(path[-1])
			self.servicePath[:] = servicePath

	def getHistoryState(self):
		return (self.history[:], self.history_pos, self.delhistpoint)

	def setHistoryState(self, state):
		self.history[:], self.history_pos, self.delhistpoint = state

	def historyBack(self):
		oldState = self.getHistoryState()
		hlen = len(self.history)
		currentPlayedRef = self.session.nav.getCurrentlyPlayingServiceOrGroup()
		if hlen > 0 and currentPlayedRef and self.history[self.history_pos][-1] != currentPlayedRef:
			self.addToHistory(currentPlayedRef)
			hlen = len(self.history)
		if hlen > 1 and self.history_pos > 0:
			self.history_pos -= 1
			self.delhistpoint = self.history_pos + 1
			self.zapToHistory(oldState=oldState)
		else:
			self.delhistpoint = self.history_pos + 1
		# self.delhistpoint = self.history_pos + 1 # TODO Do we need this?

	def historyNext(self):
		self.delhistpoint = None
		hlen = len(self.history)
		if hlen > 1 and self.history_pos < (hlen - 1):
			self.history_pos += 1
			self.zapToHistory(oldState=oldState)

	# Zap to the current entry of the history. If this needs the PIN, the history goes back to oldState until the PIN was entered.
	#
	def setHistoryPath(self, doZap=True):
		oldState, checkParentalControl = self.historyZapOptions
		self.historyZapOptions = (None, True)
		path = self.history[self.history_pos][:]
		ref = path.pop()
		groupServices = None
		if doZap and checkParentalControl and ref != self.session.nav.getCurrentlyPlayingServiceOrGroup():
			newState = self.getHistoryState()
			oldState = oldState or newState
			groupServices = self.session.nav.getGroupService(ref)
			if not parentalControl.isServicePlayable(ref, boundFunction(self.historyAfterPin, oldState, newState, self.mode), groupService=groupServices[1]):
				self.setHistoryState(oldState)
				return
		if self.isSubservices(path[0]):
			self.enterSubservices(ref)
		else:
			del self.servicePath[:]
			self.servicePath += path
		self.saveRoot()
		root = path[-1]
		cur_root = self.getRoot()
		if cur_root and cur_root != root:
			self.setRoot(root)
		if doZap:
			self.playCheckedService(ref, checkParentalControl, groupServices)
		if self.dopipzap:
			self.setCurrentSelection(self.session.pip.getCurrentService())
		else:
			self.setCurrentSelection(ref)
		self.saveChannel(ref)

	def historyAfterPin(self, oldState, newState, mode, ref, forceRestart=False):  # 'forceRestart' is used in ParentalControl.
		if self.getHistoryState() == oldState:
			self.setHistoryState(newState)
			self.zapToHistory(checkParentalControl=False)
		else:  # Another service was started while the PIN dialog was open.
			history, historyPos = newState[:2]
			self.zapAfterPin(False, mode, history[historyPos][:-1], ref)

	def historyClear(self):
		if self and self.servicelist:
			for i in range(0, len(self.history) - 1):
				del self.history[0]
			self.history_pos = len(self.history) - 1
			return True
		return False

	def historyZap(self, direction):
		count = len(self.history)
		if count > 0:
			selectedItem = self.history_pos + direction
			if selectedItem < 0:
				selectedItem = 0
			elif selectedItem > count - 1:
				selectedItem = count - 1
			self.session.openWithCallback(self.historyMenuClosed, HistoryZapSelector, [x[-1] for x in self.history], markedItem=self.history_pos, selectedItem=selectedItem)

	def historyMenuClosed(self, retval):
		if not retval:
			return
		hlen = len(self.history)
		pos = 0
		for x in self.history:
			if x[-1] == retval:
				break
			pos += 1
		oldState = self.getHistoryState()
		# self.delhistpoint = pos + 1  # TODO Do we need this?
		if pos < hlen and pos != self.history_pos:
			# tmp = self.history[pos]
			# self.history.append(tmp)
			# del self.history[pos]
			self.history_pos = pos
			self.zapToHistory(oldState=oldState)

	def saveRoot(self):
		path = ""
		for i in self.servicePath:
			path += i.toString()
			path += ";"
		if path and path != self.lastroot.value:
			if self.mode == MODE_RADIO and "FROM BOUQUET \"bouquets.tv\"" in path:
				self.setModeTv()
			elif self.mode == MODE_TV and "FROM BOUQUET \"bouquets.radio\"" in path:
				self.setModeRadio()
			self.lastroot.value = path
			self.lastroot.save()
			self.updateBouquetPath(path)

	def restoreRoot(self):
		tmp = [x for x in self.lastroot.value.split(';') if x != '']
		current = [x.toString() for x in self.servicePath]
		if tmp != current or self.rootChanged:
			self.clearPath()
			cnt = 0
			for i in tmp:
				self.servicePath.append(eServiceReference(i))
				cnt += 1
			if cnt:
				path = self.servicePath.pop()
				self.enterPath(path)
				if self.isSubservices(path):
					self.fillVirtualSubservices()
			else:
				self.showFavourites()
				self.saveRoot()
			self.rootChanged = False

	def preEnterPath(self, refstr):
		if self.servicePath and self.servicePath[0] != eServiceReference(refstr):
			pathstr = self.lastroot.value
			if pathstr is not None and refstr in pathstr:
				self.restoreRoot()
				lastservice = eServiceReference(self.lastservice.value)
				if lastservice.valid():
					self.setCurrentSelection(lastservice)
				return True
		return False

	def saveChannel(self, ref):
		if ref is not None:
			refstr = ref.toString()
		else:
			refstr = ""
		if refstr != self.lastservice.value and not Components.ParentalControl.parentalControl.isProtected(ref):
			self.lastservice.value = refstr
			self.lastservice.save()

	def setCurrentServicePath(self, path, doZap=True):
		oldState = self.getHistoryState()
		hlen = len(self.history)
		if not hlen:
			self.history.append(path)
			self.history_pos = 0
		if hlen == 1:
			self.history[self.history_pos] = path
		else:
			if path in self.history:
				self.history.remove(path)
				self.history_pos -= 1
			tmp = self.history[self.history_pos][:]
			self.history.append(tmp)
			self.history_pos += 1
			self.history[self.history_pos] = path
		self.zapToHistory(doZap, oldState=oldState)

	def getCurrentServicePath(self):
		if self.history:
			return self.history[self.history_pos]
		return None

	def recallPrevService(self):
		oldState = self.getHistoryState()
		hlen = len(self.history)
		currentPlayedRef = self.session.nav.getCurrentlyPlayingServiceOrGroup()
		if hlen > 0 and currentPlayedRef and self.history[self.history_pos][-1] != currentPlayedRef:
			self.addToHistory(currentPlayedRef)
			hlen = len(self.history)
		if hlen > 1:
			if self.isSubservices(self.history[self.history_pos][0]):  # Exit subservice!
				del self.history[self.history_pos]
				if self.history_pos > 0:
					self.history_pos -= 1
			elif self.history_pos == hlen - 1:
				tmp = self.history[self.history_pos]
				self.history[self.history_pos] = self.history[self.history_pos - 1]
				self.history[self.history_pos - 1] = tmp
			else:
				tmp = self.history[self.history_pos + 1]
				self.history[self.history_pos + 1] = self.history[self.history_pos]
				self.history[self.history_pos] = tmp
			self.zapToHistory(oldState=oldState)

	def cancel(self):
		if self.revertMode is None:
			self.restoreRoot()
			if self.dopipzap:
				self.setCurrentSelection(self.session.pip.getCurrentService())
			else:
				lastservice = eServiceReference(self.lastservice.value)
				ref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
				if ref and Components.ParentalControl.parentalControl.isProtected(ref):
					lastservice = ref
				if lastservice.valid() and self.getCurrentSelection() != lastservice:
					self.setCurrentSelection(lastservice)
		elif self.revertMode == MODE_TV and self.mode == MODE_RADIO:
			self.setModeTv()
		elif self.revertMode == MODE_RADIO and self.mode == MODE_TV:
			self.setModeRadio()
		self.asciiOff()
		self.zapBack()
		self.correctChannelNumber()
		self.editMode = False
		self.protectContextMenu = True
		self.close(None)

	def zapBack(self):
		playingref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
		if self.startServiceRef and (playingref is None or playingref != self.startServiceRef):
			self.setStartRoot(self.startRoot)
			self.new_service_played = True
			self.session.nav.playService(self.startServiceRef)
			self.saveChannel(self.startServiceRef)
		else:
			self.restoreMode()
		self.startServiceRef = None
		self.startRoot = None
		if self.dopipzap:
			self.setCurrentSelection(self.session.pip.getCurrentService())
		else:
			lastservice = eServiceReference(self.lastservice.value)
			if lastservice.valid() and self.getCurrentSelection() == lastservice:
				pass  # keep current selection
			else:
				self.setCurrentSelection(playingref)

	def setStartRoot(self, root):
		if root:
			if self.revertMode == MODE_TV:
				self.setModeTv()
			elif self.revertMode == MODE_RADIO:
				self.setModeRadio()
			self.revertMode = None
			self.enterUserbouquet(root)

	def restoreMode(self):
		if self.revertMode == MODE_TV:
			self.setModeTv()
		elif self.revertMode == MODE_RADIO:
			self.setModeRadio()
		self.revertMode = None

	def correctChannelNumber(self):
		current_ref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
		if self.dopipzap:
			tmp_mode = config.servicelist.lastmode.value
			tmp_root = self.getRoot()
			tmp_ref = self.getCurrentSelection()
			pip_ref = self.session.pip.getCurrentService()
			if tmp_ref and pip_ref and tmp_ref != pip_ref:
				self.revertMode = None
				return
			if self.mainScreenMode == "tv":
				self.setModeTv()
			elif self.mainScreenMode == "radio":
				self.setModeRadio()
			if self.mainScreenRoot:
				self.setRoot(self.mainScreenRoot)
				self.setCurrentSelection(current_ref)
		selected_ref = self.getCurrentSelection()
		if selected_ref and current_ref and selected_ref.getChannelNum() != current_ref.getChannelNum():
			oldref = self.session.nav.currentlyPlayingServiceReference
			if oldref and (selected_ref == oldref or (oldref != current_ref and selected_ref == current_ref)):
				self.session.nav.currentlyPlayingServiceOrGroup = selected_ref
				self.session.nav.pnav.navEvent(iPlayableService.evStart)
		if self.dopipzap:
			if tmp_mode == "tv":
				self.setModeTv()
			elif tmp_mode == "radio":
				self.setModeRadio()
			self.enterUserbouquet(tmp_root)
			self.modetitle = _(" (PiP)")
			self.buildTitleString()
			if tmp_ref and pip_ref and tmp_ref.getChannelNum() != pip_ref.getChannelNum():
				self.session.pip.currentService = tmp_ref
			self.setCurrentSelection(tmp_ref)
		self.revertMode = None


class RadioInfoBar(Screen):
	def __init__(self, session):
		Screen.__init__(self, session)
		self["RdsDecoder"] = RdsDecoder(self.session.nav)


class ChannelSelectionRadio(ChannelSelectionBase, ChannelSelectionEdit, ChannelSelectionEPG, InfoBarBase, SelectionEventInfo):

	def __init__(self, session, infobar):
		ChannelSelectionBase.__init__(self, session)
		ChannelSelectionEdit.__init__(self)
		ChannelSelectionEPG.__init__(self)
		InfoBarBase.__init__(self)
		SelectionEventInfo.__init__(self)
		self.infobar = infobar
		self.startServiceRef = None
		self["DabImage"] = Pixmap()
		self["DabImage"].hide()
		self.ignoreWidgets.append("DabImage")
		self.onFirstExecBegin.append(self.onCreate)

		self.info = session.instantiateDialog(RadioInfoBar)  # our simple infobar

		self["key_menu"] = StaticText(_("MENU"))
		self["key_info"] = StaticText(_("INFO"))

		self["actions"] = ActionMap(["OkCancelActions", "TvRadioActions"],
			{
				"keyTV": self.cancel,
				"keyRadio": self.cancel,
				"cancel": self.cancel,
				"ok": self.channelSelected,
				"audio": self.audioSelection
			})

		self.__event_tracker = ServiceEventTracker(screen=self, eventmap={
				iPlayableService.evStart: self.__evServiceStart,
				iPlayableService.evEnd: self.__evServiceEnd
			})

########## RDS Radiotext / Rass Support BEGIN
		self.infobar = infobar  # reference to real infobar (the one and only)
		self["RdsDecoder"] = self.info["RdsDecoder"]
		self["rdsActions"] = HelpableActionMap(self, ["InfobarRdsActions"],
		{
			"startRassInteractive": (self.startRassInteractive, _("View Rass interactive..."))
		}, -1)
		self["rdsActions"].setEnabled(False)
		infobar.rds_display.onRassInteractivePossibilityChanged.append(self.RassInteractivePossibilityChanged)
		self.onClose.append(self.__onClose)
		self.onShow.append(self.updateRadioLayout)
		self.onHide.append(self.hideRadioLayout)

	def createServiceList(self):
		return ServiceListLegacy(self)

	def getRadioSkinName(self):
		reference = self.session.nav.getCurrentlyPlayingServiceReference()
		isDAB = reference and reference.type == eServiceReference.idServiceDAB
		if isDAB and findSkinScreen("ChannelSelectionRadioDABWithEPG"):
			return "ChannelSelectionRadioDABWithEPG"
		if config.skin.primary_skin.value == EMERGENCY_SKIN:
			skinName = "ChannelSelectionRadioDAB" if isDAB else "ChannelSelectionRadioHD"
			if findSkinScreen(skinName):
				return skinName
		return "ChannelSelectionRadio"

	def reloadSkin(self):
		skinName = self.getRadioSkinName()
		self.reloadChannelListSkin(skinName, borderless=skinName != "ChannelSelectionRadio")
		if self.shown:
			self.updateRadioLayout()

	def updateRadioLayout(self):
		if not self.shown:
			return
		if self.skinName != self.getRadioSkinName():
			self.reloadSkin()
			return
		picture = self["DabImage"]
		if self.skinName in ("ChannelSelectionRadio", "ChannelSelectionRadioDABWithEPG"):
			self.info.show()
		else:
			self.info.hide()
		if picture.skinAttributes:
			self.infobar.setRadioListVisible(True, picture)
			self.infobar.dab_slide_display.slideshowChanged()
		else:
			self.infobar.rds_display.setSuppressed(True)
			self.infobar.dab_slide_display.setRadioListVisible(self.skinName != "ChannelSelectionRadio")

	def hideRadioLayout(self):
		self.info.hide()
		self.infobar.setRadioListVisible(False)

	def __onClose(self):
		lastservice = eServiceReference(config.tv.lastservice.value)
		self.session.nav.playService(lastservice)

	def startRassInteractive(self):
		self.infobar.dab_slide_display.rassPictureAvailable()
		self.info.hide()
		self.infobar.rass_interactive = self.session.openWithCallback(self.RassInteractiveClosed, RassInteractive)

	def RassInteractiveClosed(self):
		self.infobar.rass_interactive = None
		self.infobar.RassSlidePicChanged()

	def RassInteractivePossibilityChanged(self, state):
		self["rdsActions"].setEnabled(state)
########## RDS Radiotext / Rass Support END

	def cancel(self):
		self.infobar.rds_display.onRassInteractivePossibilityChanged.remove(self.RassInteractivePossibilityChanged)
		#set previous tv service
		self.close(None)

	def __evServiceStart(self):
		service = self.session.nav.getCurrentService()
		if service:
			info = service.info()
			if info:
				refstr = info.getInfoString(iServiceInformation.sServiceref)
				self.servicelist.setPlayableIgnoreService(eServiceReference(refstr))
		self.updateRadioLayout()

	def __evServiceEnd(self):
		self.servicelist.setPlayableIgnoreService(eServiceReference())

	def saveRoot(self):
		path = ''
		for i in self.servicePathRadio:
			path += i.toString()
			path += ';'
		if path and path != config.radio.lastroot.value:
			config.radio.lastroot.value = path
			config.radio.lastroot.save()
			self.updateBouquetPath(path)

	def restoreRoot(self):
		tmp = [x for x in config.radio.lastroot.value.split(';') if x != '']
		current = [x.toString() for x in self.servicePath]
		if tmp != current or self.rootChanged:
			cnt = 0
			for i in tmp:
				self.servicePathRadio.append(eServiceReference(i))
				cnt += 1
			if cnt:
				path = self.servicePathRadio.pop()
				self.enterPath(path)
			else:
				self.showFavourites()
				self.saveRoot()
			self.rootChanged = False

	def preEnterPath(self, refstr):
		if self.servicePathRadio and self.servicePathRadio[0] != eServiceReference(refstr):
			pathstr = config.radio.lastroot.value
			if pathstr is not None and refstr in pathstr:
				self.restoreRoot()
				lastservice = eServiceReference(config.radio.lastservice.value)
				if lastservice.valid():
					self.setCurrentSelection(lastservice)
				return True
		return False

	def onCreate(self):
		self.setRadioMode()
		self.restoreRoot()
		currentservice = self.session.nav.getCurrentlyPlayingServiceOrGroup()
		if isRadioServiceReference(currentservice):
			lastservice = currentservice
			config.radio.lastservice.value = lastservice.toString()
			config.radio.lastservice.save()
		else:
			lastservice = eServiceReference(config.radio.lastservice.value)
		if lastservice.valid():
			self.servicelist.setCurrent(lastservice)
			if config.usage.e1like_radio_mode_last_play.value:
				self.session.nav.playService(lastservice)
			else:
				self.session.nav.stopService()
		else:
			self.session.nav.stopService()

	def channelSelected(self, doClose=False):  # just return selected service
		ref = self.getCurrentSelection()
		if self.channelMoveSelectMode:
			self.toggleChannelMoveMark()
		elif self.movemode:
			self.toggleMoveMarked()
		elif (ref.flags & eServiceReference.flagDirectory) == eServiceReference.flagDirectory:
			self.enterPath(ref)
			self.gotoCurrentServiceOrProvider(ref)
		elif self.bouquet_mark_edit != OFF:
			if not (self.bouquet_mark_edit == EDIT_ALTERNATIVES and ref.flags & eServiceReference.isGroup):
				self.doMark()
		elif not (ref.flags & eServiceReference.isMarker):  # no marker
			cur_root = self.getRoot()
			if not cur_root or not (cur_root.flags & eServiceReference.isGroup):
				playingref = self.session.nav.getCurrentlyPlayingServiceOrGroup()
				if playingref is None or playingref != ref:
					self.session.nav.playService(ref)
					config.radio.lastservice.value = ref.toString()
					config.radio.lastservice.save()
				self.saveRoot()

	def zapBack(self):
		self.channelSelected()

	def audioSelection(self):
		Screens.InfoBar.InfoBar.instance and Screens.InfoBar.InfoBar.instance.audioSelection()


class SimpleChannelSelection(ChannelSelectionBase, SelectionEventInfo):
	def __init__(self, session, title, currentBouquet=False, returnBouquet=False, setService=None, setBouquet=None):
		ChannelSelectionBase.__init__(self, session)
		self["list"] = ServiceListLegacy(self)  # Force legacy list
		self.servicelist = self["list"]
		SelectionEventInfo.__init__(self)

		self["key_menu"] = StaticText(_("MENU"))
		self["key_info"] = StaticText(_("INFO"))

		self["actions"] = ActionMap(["OkCancelActions", "TvRadioActions"],
			{
				"cancel": self.close,
				"ok": self.channelSelected,
				"epg": self.channelSelected,
				"keyRadio": self.setModeRadio,
				"keyTV": self.setModeTv,
				"toggleTvRadio": self.toggleTVRadio,
			})
		self.bouquet_mark_edit = OFF
		if isinstance(title, str):
			self.maintitle = title
		self.currentBouquet = currentBouquet
		self.returnBouquet = returnBouquet
		self.setService = setService
		self.setBouquet = setBouquet
		self.onLayoutFinish.append(self.layoutFinished)

	def layoutFinished(self):
		self.setModeTv()
		if self.currentBouquet or self.setBouquet:
			ref = self.setBouquet or Screens.InfoBar.InfoBar.instance.servicelist.getRoot()
			if ref:
				self.enterPath(ref)
				self.gotoCurrentServiceOrProvider(ref)
		if self.setService:
			self.setCurrentSelection(self.setService)

	def reloadChannelListSkin(self, skinName, borderless):
		if borderless:
			# Clear the old window's child inset when switching from a bordered list.
			self.instance.setFlag(eWindow.wfNoBorder)
			self.instance.child().move(ePoint(0, 0))
		else:
			self.instance.clearFlag(eWindow.wfNoBorder)
		selection = self.getCurrentSelection()
		self.skinName = skinName
		Screen.reloadSkin(self)
		self.setCurrentSelection(selection)

	def saveRoot(self):
		pass

	def keyRecord(self):
		return 0

	def channelSelected(self):  # just return selected service
		ref = self.getCurrentSelection()
		if (ref.flags & eServiceReference.flagDirectory) == eServiceReference.flagDirectory:
			self.enterPath(ref)
			self.gotoCurrentServiceOrProvider(ref)
		elif not (ref.flags & eServiceReference.isMarker):
			ref = self.getCurrentSelection()
			if self.returnBouquet and len(self.servicePath):
				self.close(ref, self.servicePath[-1])
			else:
				self.close(ref)

	def setModeTv(self):
		self.setTvMode()
		self.showFavourites()

	def setModeRadio(self):
		self.setRadioMode()
		self.showFavourites()

	def toggleTVRadio(self):
		if self.mode == MODE_TV:
			self.setModeRadio()
		else:
			self.setModeTv()

	def getMutableList(self, root=None):
		return None


class HistoryZapSelector(Screen):
	# HISTORY_SPACER = 0
	# HISTORY_MARKER = 1
	# HISTORY_SERVICE_NAME = 2
	# HISTORY_EVENT_NAME = 3
	# HISTORY_EVENT_DESCRIPTION = 4
	# HISTORY_EVENT_DURATION = 5
	# HISTORY_SERVICE_PICON = 6
	HISTORY_SERVICE_REFERENCE = 7

	def __init__(self, session, serviceReferences, markedItem=0, selectedItem=0):
		Screen.__init__(self, session, enableHelp=True)
		self.skinName = ["HistoryZap", "HistoryZapSelector"]
		self.setTitle(_("History Zap"))
		serviceHandler = eServiceCenter.getInstance()
		historyList = []
		for index, serviceReference in enumerate(serviceReferences):
			info = serviceHandler.info(serviceReference)
			if info:
				serviceName = info.getName(serviceReference) or ""
				eventName = ""
				eventDescription = ""
				eventDuration = ""
				event = info.getEvent(serviceReference)
				if event:
					eventName = event.getEventName() or ""
					eventDescription = event.getShortDescription()
					if not eventDescription:
						eventDescription = event.getExtendedDescription() or ""
					begin = event.getBeginTime()
					if begin:
						end = begin + event.getDuration()
						remaining = (end - int(time())) // 60
						prefix = "+" if remaining > 0 else ""
						localBegin = localtime(begin)
						localEnd = localtime(end)
						eventDuration = f"{strftime(config.usage.time.short.value, localBegin)}  -  {strftime(config.usage.time.short.value, localEnd)}    ({prefix}{ngettext('%d Min', '%d Mins', remaining) % remaining})"
				servicePicon = getChannelSelectionPiconName(str(ServiceReference(serviceReference)))
				servicePicon = loadPNG(servicePicon) if servicePicon else ""
				historyList.append(("", index == markedItem and "\u00BB" or "", serviceName, eventName, eventDescription, eventDuration, servicePicon, serviceReference))
		if config.usage.zapHistorySort.value == 0:
			historyList.reverse()
			self.selectedItem = len(historyList) - selectedItem - 1
		else:
			self.selectedItem = selectedItem
		indexNames = {
			# "Spacer": 0,  # This is a legacy value that is not actively used.  This index can be reassigned to something more useful.
			"ServiceMarker": 1,
			"ServiceName": 2,
			"EventName": 3,
			"EventDescription": 4,
			"EventDuration": 5,
			"ServicePicon": 6,
			# "ServiceReference": 7  # This is for internal use only.
		}
		self["menu"] = List(historyList, indexNames=indexNames)
		self["key_red"] = StaticText(_("Cancel"))
		self["key_green"] = StaticText(_("Select"))
		self["actions"] = HelpableActionMap(self, ["SelectCancelActions"], {
			"select": (self.keySelect, _("Select the currently highlighted service")),
			"cancel": (self.keyCancel, _("Cancel the service history zap"))
		}, prio=0, description=_("History Zap Actions"))
		previousNext = ("previous", "next") if config.usage.zapHistorySort.value else ("next", "previous")
		self["navigationActions"] = HelpableActionMap(self, ["NavigationActions", "PreviousNextActions"], {
			"left": (self["menu"].goTop, _("Move to the last line / screen")),
			"top": (self["menu"].goTop, _("Move to the first line / screen")),
			"pageUp": (self["menu"].goPageUp, _("Move up a screen")),
			"up": (self["menu"].goLineUp, _("Move up a line")),
			previousNext[0]: (self["menu"].goLineUp, _("Move up a line")),
			previousNext[1]: (self["menu"].goLineDown, _("Move down a line")),
			"down": (self["menu"].goLineDown, _("Move down a line")),
			"pageDown": (self["menu"].goPageDown, _("Move down a screen")),
			"bottom": (self["menu"].goBottom, _("Move to the last line / screen")),
			"right": (self["menu"].goBottom, _("Move to the first line / screen"))
		}, prio=0, description=_("History Zap Navigation Actions"))
		self.onLayoutFinish.append(self.layoutFinished)

	def layoutFinished(self):
		self["menu"].enableAutoNavigation(False)
		self["menu"].setIndex(self.selectedItem)

	def keyCancel(self):
		self.close(None)  # Send None to tell the calling code that the selection was canceled.

	def keySelect(self):
		current = self["menu"].getCurrent()
		self.close(current and current[self.HISTORY_SERVICE_REFERENCE])  # Send the selected ServiceReference to the calling code.


class ChannelSelectionSetup(Setup):
	def __init__(self, session):
		Setup.__init__(self, session=session, setup="ChannelSelection")
		self.addSaveNotifier(self.onUpdateSettings)
		self.onClose.append(self.clearSaveNotifiers)

	def onUpdateSettings(self):
		ChannelSelectionSetup.updateSettings(self.session)

	@staticmethod
	def updateSettings(session, force=False):
		styleChanged = False
		styleScreenChanged = force or config.channelSelection.screenStyle.isChanged() or config.channelSelection.widgetStyle.isChanged()
		if not styleScreenChanged:
			for setting in ("showNumber", "showPicon", "showServiceTypeIcon", "showCryptoIcon", "recordIndicatorMode", "piconRatio"):
				if getattr(config.channelSelection, setting).isChanged():
					styleChanged = True
					break
			if styleChanged:
				from Screens.InfoBar import InfoBar
				InfoBarInstance = InfoBar.instance
				if InfoBarInstance is not None and InfoBarInstance.servicelist is not None:
					InfoBarInstance.servicelist.servicelist.readTemplate(config.channelSelection.widgetStyle.value)
		else:
			InfoBarInstance = Screens.InfoBar.InfoBar.instance
			if InfoBarInstance is not None and InfoBarInstance.servicelist is not None:
				oldDialogIndex = (-1, None)
				oldSummarys = InfoBarInstance.servicelist.summaries[:]
				for index, dialog in enumerate(session.dialog_stack):
					if isinstance(dialog[0], ChannelSelection):
						oldDialogIndex = (index, dialog[1])
				oldServiceList = InfoBarInstance.servicelist
				lastSettings = (config.servicelist.lastmode, config.tv.lastservice, config.tv.lastroot, config.radio.lastservice, config.radio.lastroot)
				lastValues = [x.value for x in lastSettings]
				ChannelSelection.instance = None
				InfoBarInstance.servicelist = session.instantiateDialog(ChannelSelection)
				for setting, value in zip(lastSettings, lastValues):  # Undo the startup service override, keep the running service.
					setting.value = value
				InfoBarInstance.servicelist.history_tv = oldServiceList.history_tv
				InfoBarInstance.servicelist.history_radio = oldServiceList.history_radio
				InfoBarInstance.servicelist.history = InfoBarInstance.servicelist.history_radio if oldServiceList.history is oldServiceList.history_radio else InfoBarInstance.servicelist.history_tv
				InfoBarInstance.servicelist.history_pos = oldServiceList.history_pos
				InfoBarInstance.connectRadioOverlays()
				InfoBarInstance.servicelist.summaries = oldSummarys
				InfoBarInstance.servicelist.isTmp = False
				InfoBarInstance.servicelist.callback = None
				if oldDialogIndex[0] != -1:
					session.dialog_stack[oldDialogIndex[0]] = (InfoBarInstance.servicelist, oldDialogIndex[1])
