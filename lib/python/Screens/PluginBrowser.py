# -*- coding: utf-8 -*-
import os
import math
from fnmatch import fnmatchcase
from skin import parseColor
from time import time
from fnmatch import fnmatchcase
from re import compile
from shutil import copytree, move
from os import makedirs, readlink, stat, statvfs, symlink, unlink
from os.path import basename, dirname, exists, isdir, islink, join, lexists, realpath
from twisted.internet.threads import deferToThread

from Screens.Screen import Screen
from Screens.ParentalControlSetup import ProtectedScreen
from enigma import eDVBDB, eInternetCheck, eTimer, gRGB, eSize, ePoint, getDesktop

from Components.ActionMap import ActionMap, NumberActionMap, HelpableActionMap, HelpableNumberActionMap
from Components.config import config, ConfigSubsection, ConfigSelection, ConfigYesNo, ConfigText, configfile
from Components.ConfigList import ConfigListScreen
from Components.PluginComponent import plugins, pluginComponent
from Components.PluginList import *
from Components.Label import Label
from Components.ScrollLabel import ScrollLabel
from Components.Language import language
from Components.ServiceList import refreshServiceList
from Components.Harddisk import harddiskmanager
from Components.Sources.StaticText import StaticText
from Components.SystemInfo import BoxInfo, getBoxDisplayName
from Components.Sources.List import List
from Components import Opkg
from Components.Opkg import opkgAddDestination, opkgExtraDestinations, opkgDestinations, OpkgComponent
from Components.Pixmap import Pixmap
from Screens.MessageBox import MessageBox
from Screens.ChoiceBox import ChoiceBox
from Screens.Processing import Processing
from Screens.Screen import Screen, ScreenSummary
from Screens.Console import Console
from Screens.Setup import Setup
from Screens.Toast import Toast
from Screens.Standby import TryQuitMainloop
from Screens.VirtualKeyBoard import VirtualKeyBoard
from Plugins.Plugin import PluginDescriptor
from Tools.Directories import fileExists, fileReadLines, fileWriteLine, resolveFilename, SCOPE_PLUGINS, SCOPE_CURRENT_SKIN, SCOPE_GUISKIN
from Tools.LoadPixmap import LoadPixmap
from Tools.NumericalTextInput import NumericalTextInput

language.addCallback(plugins.reloadPlugins)

config.misc.pluginbrowser = ConfigSubsection()
config.misc.pluginbrowser.plugin_order = ConfigText(default="")

config.pluginfilter = ConfigSubsection()
config.usage.piconInstallLocation = ConfigSelection(default="/", choices=[("/", _("Internal flash"))])
config.pluginfilter.display = ConfigYesNo(default=True)
config.pluginfilter.drivers = ConfigYesNo(default=True)
config.pluginfilter.extensions = ConfigYesNo(default=True)
config.pluginfilter.extraopkgpackages = ConfigYesNo(default=False)
config.pluginfilter.kodiaddons = ConfigYesNo(default=True)
config.pluginfilter.kernel = ConfigYesNo(default=False)  # This uses the KERNEL_PREFIX rather than the standard ENIGMA_PREFIX!
config.pluginfilter.m2k = ConfigYesNo(default=True)
config.pluginfilter.picons = ConfigYesNo(default=True)
config.pluginfilter.pli = ConfigYesNo(default=False)
config.pluginfilter.security = ConfigYesNo(default=True)
config.pluginfilter.settings = ConfigYesNo(default=True)
config.pluginfilter.skincomponents = ConfigYesNo(default=True)
config.pluginfilter.skinpacks = ConfigYesNo(default=True)
config.pluginfilter.skins = ConfigYesNo(default=True)
config.pluginfilter.softcams = ConfigYesNo(default=True)
config.pluginfilter.src = ConfigYesNo(default=False)
config.pluginfilter.subscription = ConfigYesNo(default=True)
config.pluginfilter.systemplugins = ConfigYesNo(default=True)
config.pluginfilter.vix = ConfigYesNo(default=False)
config.pluginfilter.weblinks = ConfigYesNo(default=True)
config.pluginfilter.userfeed = ConfigText(default="https://", fixed_size=False)

MODULE_NAME = __name__.split(".")[-1]

INTERNET_TIMEOUT = 3
INTERNET_CHECK_VALID = 30 * 60  # Re-check if the last successful check is older than this, in seconds.
FEED_SERVER = "google.com"
ENIGMA_PREFIX = "enigma2-plugin-%s"
KODI_ADDON_PREFIX = "kodi-addon-%s"
PACKAGE_PREFIX = "%s"
SOFTCAM_PREFIX = "enigma2-plugin-softcams-%s"
KERNEL_PREFIX = "kernel-module-%s"

PLUGIN_CATEGORIES = {
	"": _("Other Packages"),
	"display": _("Display Skin Packages"),
	"drivers": _("Driver Packages"),
	"extensions": _("Extension Packages"),
	"extraopkgpackages": _("Development Packages"),
	"kernel": _("Kernel Packages"),
	"kodiaddons": _("Kodi Add-on Packages"),
	"m2k": _("M2k Packages"),
	"picons": _("Picon Packages"),
	"pli": _("OpenPLi Packages"),
	"security": _("Security Packages"),
	"settings": _("Setting Packages"),
	"skincomponents": _("Skin Component Packages"),
	"skinpacks": _("Plugin Skin Packages"),
	"skins": _("Skin Packages"),
	"softcams": _("Softcam Packages"),
	"src": _("Source Packages"),
	"subscription": _("Subscription Packages"),
	"systemplugins": _("System Plugin Packages"),
	"vix": _("OpenViX Packages"),
	"weblinks": _("Web Link Packages")
}
PACKAGE_CATEGORIES = {
	"": _("Other Packages"),
	"base": _("Base Packages"),
	# "base/utils": _("Base Utility Packages"),
	"base/shell": _("Base Shell Packages"),
	"console": _("Console Packages"),
	# "console/admin": _("Console Administrative Packages"),  # Now bundled into the "Other Packages" category.
	# "console/multimedia": _("Console Multimedia Packages"),  # Now bundled into the "Other Packages" category.
	"console/network": _("Console Network Packages"),
	"console/utils": _("Console Utility Packages"),
	"devel": _("Development Packages"),
	"devel/python": _("Python Development Packages"),
	# "doc": _("Documentation Packages"),  # Now bundled into the "Other Packages" category.
	# "enigma2": _("Enigma2 Packages"),  # Now bundled into the "Other Packages" category.
	# "font": _("Font Packages"),  # Now bundled into the "Other Packages" category.
	"kernel": _("Kernel Packages"),
	"libs": _("Library Packages"),
	"multimedia": _("Multimedia Packages"),
	"network": _("Network Packages"),
	"plugin": _("Plugin Packages"),
	"universe/otherosfs": _("File System Packages"),
	"utils": _("Utility Packages"),
	"x11": _("X11 Packages")
}
PACKAGE_CATEGORY_MAPPINGS = {
	"console/tools": "console/utils",
	"python-devel": "devel/python",
	"net": "network",
	"kernel/modules": "kernel",
	"libs/multimedia": "libs",
	"libs/network": "libs",
	"x11/base": "x11",
	"x11/fonts": "x11",
	"x11/gnome": "x11",
	"x11/gnome/libs": "x11",
	"x11/libs": "x11",
	"x11/utils": "x11"
}


def getDesktopSize():
	s = getDesktop(0).size()
	return (s.width(), s.height())


def isFullHD():
	desktopSize = getDesktopSize()
	return desktopSize[0] == 1920


def isUHD():
	desktopSize = getDesktopSize()
	return desktopSize[0] == 2560 or desktopSize[0] == 3840


class PluginBrowserSummary(ScreenSummary):
	def __init__(self, session, parent):
		ScreenSummary.__init__(self, session, parent=parent)
		self.skinName = ["PluginBrowserSummary"]
		self["entry"] = StaticText()
		self["value"] = StaticText()
		self.onShow.append(self.addWatcher)
		self.onHide.append(self.removeWatcher)

	def addWatcher(self):
		self.parent.onChangedEntry.append(self.selectionChanged)
		self.parent.selectionChanged()

	def removeWatcher(self):
		self.parent.onChangedEntry.remove(self.selectionChanged)

	def selectionChanged(self, name, description):
		self["entry"].setText(name)
		self["value"].setText(description)


class PluginBrowser(Screen, NumericalTextInput, ProtectedScreen):
	protectionSections = ("plugin_browser",)

	def __init__(self, session):
		Screen.__init__(self, session)
		NumericalTextInput.__init__(self, handleTimeout=False, mode="SearchUpper")
		self.setTitle(_("Plugin browser"))
		ProtectedScreen.__init__(self)

		self.firsttime = True
		self.internetCheckedTime = None
		self.internetCheckThread = None

		self["key_red"] = self["red"] = Label("Remove plugins")
		self["key_green"] = self["green"] = Label("Download plugins")
		self["key_yellow"] = self["yellow"] = Label("Update plugins")
		self["key_blue"] = self["blue"] = Label()
		self["key_menu"] = Label("MENU")
		self["quickselect"] = Label()
		self["quickselect"].hide()
		self["description"] = Label()
		self.list = []
		self["pluginList"] = List([])
		self["list"] = PluginList(self.list)

		self["actions"] = ActionMap(["WizardActions", "MenuActions"],
		{
			"ok": self.save,
			"back": self.close,
			"menu": self.menu,
		})
		self["PluginDownloadActions"] = ActionMap(["ColorActions"],
		{
			"red": self.delete,
			"green": self.download,
			"yellow": self.update
		})
		self["DirectionActions"] = ActionMap(["DirectionActions"],
		{
			"moveUp": self.moveUp,
			"moveDown": self.moveDown
		})
		self["NumberActions"] = NumberActionMap(["NumberActions"],
		{
			"1": self.keyNumberGlobal,
			"2": self.keyNumberGlobal,
			"3": self.keyNumberGlobal,
			"4": self.keyNumberGlobal,
			"5": self.keyNumberGlobal,
			"6": self.keyNumberGlobal,
			"7": self.keyNumberGlobal,
			"8": self.keyNumberGlobal,
			"9": self.keyNumberGlobal,
			"0": self.keyNumberGlobal
		})
		self["HelpActions"] = ActionMap(["HelpActions"],
		{
			"displayHelp": self.showHelp,
		})
		self.help = False

		self.number = 0
		self.nextNumberTimer = eTimer()
		self.nextNumberTimer.callback.append(self.okbuttonClick)

		self.onChangedEntry = []
		self["pluginList"].onSelectionChanged.append(self.selectionChanged)
		self["list"].onSelectionChanged.append(self.selectionChanged)
		self.listWidth = 1280
		self.listHeight = 720
		self.updateList()
		self.onLayoutFinish.append(self.saveListsize)
		if config.pluginfilter.userfeed.value != "https://" and not fileExists("/etc/opkg/user-feed.conf"):
			self.protectedCallback(self.createFeedConfig)()
		self.callLater(self.protectedCallback(self.checkWarnings))
		self.onClose.append(self.closeInternetCheck)

	def closeInternetCheck(self):
		if self.internetCheckThread:
			Processing.instance.hideProgress()
			self.internetCheckThread.callback.get().clear()
			self.internetCheckThread = None

	def saveListsize(self):
		self.listWidth = 1280
		self.listHeight = 720
		if self["list"].instance:
			listsize = self["list"].instance.size()
			self.listWidth = listsize.width()
			self.listHeight = listsize.height()
		self.updateList()

	def createSummary(self):
		return PluginBrowserSummary

	def selectionChanged(self):
		item = self["pluginList"].getCurrent()
		if not item:
			item = self["list"].getCurrent()
		if item:
			p = item[0]
			name = p.name
			desc = p.description
		else:
			name = "-"
			desc = ""
		for cb in self.onChangedEntry:
			cb(name, desc)

	def createFeedConfig(self):
		if hasattr(self, "opkgComponent") and self.opkgComponent:
		    return

		def createFeedConfigCallback(event, eventData):
			if event == self.opkgComponent.EVENT_CLEAN_ERROR:
				print("[PluginBrowser] Error: There was an issue in the feed update! Please reboot and check the file system for any errors.")
			elif event in (self.opkgComponent.EVENT_DOWNLOAD, self.opkgComponent.EVENT_UPDATED):
				print(f"[PluginBrowser] Feed '{eventData}' {'downloaded' if event == self.opkgComponent.EVENT_DOWNLOAD else 'updated'}.")
			elif event == self.opkgComponent.EVENT_REFRESH_DONE:
				if eventData:
					print(f"[PluginBrowser] Warning: {eventData} feed(s) were unable to be reloaded!")
					self["PluginDownloadActions"].setEnabled(False)
				else:
					print("[PluginBrowser] Feed update completed successfully.")
					self["PluginDownloadActions"].setEnabled(True)
			elif event == self.opkgComponent.EVENT_DONE:
				Processing.instance.hideProgress()
				self["actions"].setEnabled(True)
				self.opkgComponent = None
		fileWriteLine("/etc/opkg/user-feed.conf", f"src/gz user-feeds {config.pluginfilter.userfeed.value}\n", source=MODULE_NAME)
		self.opkgComponent = OpkgComponent()
		self.opkgComponent.addCallback(createFeedConfigCallback)
		self.opkgComponent.runCommand(self.opkgComponent.CMD_CLEAN_REFRESH)
		Processing.instance.setDescription(_("Please wait while feeds are updated..."))
		Processing.instance.showProgress(endless=True)
		self["actions"].setEnabled(False)
		self["PluginDownloadActions"].setEnabled(False)

	def checkWarnings(self):
		if len(plugins.warnings):
			text = _("Some plugins are not available:\n")
			for (pluginname, error) in plugins.warnings:
				text += "%s (%s)\n" % (pluginname, error)
			plugins.resetWarnings()
			self.session.open(MessageBox, text=text, type=MessageBox.TYPE_WARNING)

	def save(self):
		self.run()

	def run(self):
		current = self["pluginList"].getCurrent()
		if not current:
			current = self["list"].getCurrent()
		if current:
			plugin = current[0]
			plugin(session=self.session)
		self.help = False

	def setDefaultList(self, answer):
		if answer:
			config.misc.pluginbrowser.plugin_order.value = ""
			config.misc.pluginbrowser.plugin_order.save()
			self.updateList()

	def keyNumberGlobal(self, number):
		if number == 0 and self.number == 0:
			if len(self.list) > 0 and config.misc.pluginbrowser.plugin_order.value != "":
				self.session.openWithCallback(self.setDefaultList, MessageBox, _("Sort plugins list to default?"), MessageBox.TYPE_YESNO)
		else:
			self.number = self.number * 10 + number
			if self.number and self.number <= len(self.list):
				if number * 10 > len(self.list) or self.number >= 10:
					self.okbuttonClick()
				else:
					self.nextNumberTimer.start(1400, True)
			else:
				self.resetNumberKey()

	def okbuttonClick(self):
		self["pluginList"].setCurrentIndex(self.number - 1)
		self.resetNumberKey()
		self.run()

	def resetNumberKey(self):
		self.nextNumberTimer.stop()
		self.number = 0

	def moveUp(self):
		self.move(-1)

	def moveDown(self):
		self.move(1)

	def move(self, direction):
		if len(self.list) > 1:
			currentIndex = self["pluginList"].getSelectedIndex()
			swapIndex = (currentIndex + direction) % len(self.list)
			self.list[currentIndex], self.list[swapIndex] = self.list[swapIndex], self.list[currentIndex]
			self["pluginList"].setList(self.list)
			self["pluginList"].setCurrentIndex(swapIndex)
			plugin_order = [x[0].path[24:] for x in self.list]
			config.misc.pluginbrowser.plugin_order.value = ",".join(plugin_order)
			config.misc.pluginbrowser.plugin_order.save()

	def updateList(self, showHelp=False):
		self.list = []
		pluginlist = plugins.getPlugins(PluginDescriptor.WHERE_PLUGINMENU)[:]
		for x in config.misc.pluginbrowser.plugin_order.value.split(","):
			plugin = [p for p in pluginlist if p.path[24:] == x]
			if plugin:
				self.list.append(plugin[0])
				pluginlist.remove(plugin[0])
		self.list.extend(pluginlist)
		defaultIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/plugin.png"))
		listEntries = []
		for idx, plugin in enumerate(self.list, start=1):
			name = plugin.name
			if config.misc.menu_show_numbers.value or showHelp:
				name = "%d %s" % (idx, name)
			listEntries.append((plugin, name, plugin.description, plugin.icon or defaultIcon))
		self["pluginList"].setList(listEntries)
		try:
			pluginEntries = [PluginEntryComponent(plugin, self.listWidth) for plugin in self.list]
			if config.misc.menu_show_numbers.value or showHelp:
				for x in enumerate(pluginEntries):
					tmp = list(x[1][1])
					tmp[7] = "%s %s" % (x[0] + 1, tmp[7])
					x[1][1] = tuple(tmp)
			self["list"].l.setList(pluginEntries)
		except Exception as e:
			print(f"[PluginBrowser] PluginList widget error: {e}")

	def showHelp(self):
		if config.misc.menu_show_numbers.value:
			self.help = not self.help
			self.updateList(self.help)

	def menu(self):
		old_style = config.misc.plugin_style.value

		def restartGUICallback(answer):
			if answer:
				self.session.open(TryQuitMainloop, 3)
			else:
				self.close()

		def keyMenuCallback(*args):
			feed_file = "/etc/opkg/user-feed.conf"
			if config.pluginfilter.userfeed.value != "https://":
				current_feed = ""
				if exists(feed_file):
					lines = fileReadLines(feed_file)
					if lines:
					    current_feed = lines[0].split(" ")[-1].strip()
				if config.pluginfilter.userfeed.value != current_feed:
					self.createFeedConfig()
			elif exists(feed_file):
				unlink(feed_file)

			self.checkWarnings()

			new_style = config.misc.plugin_style.value

			if old_style != new_style:
				if old_style == "list" or new_style == "list":
					self.session.openWithCallback(
						restartGUICallback,
						MessageBox,
						_("Restart Enigma2 GUI to apply the new Plugin Browser layout?"),
						MessageBox.TYPE_YESNO
					)
				else:
					self.close()
				return

			self.updateList()

		self.session.openWithCallback(keyMenuCallback, PluginBrowserSetup)

	def delete(self):
		self.session.openWithCallback(self.PackageActionClosed, PackageAction, PackageAction.MODE_REMOVE)

	def download(self):
		if self.isInternetCheckValid():
			self.session.openWithCallback(self.PackageActionClosed, PackageAction, PackageAction.MODE_INSTALL)
			self.firstTime = False
		else:
			self.startInternetCheck(PackageAction.MODE_INSTALL)

	def update(self):
		if self.isInternetCheckValid():
			self.session.openWithCallback(self.PackageActionClosed, PackageAction, PackageAction.MODE_UPDATE)
		else:
			self.startInternetCheck(PackageAction.MODE_UPDATE)

	def PackageActionClosed(self):
		self.checkWarnings()
		self.updateList()

	def startInternetCheck(self, mode):
		self["key_green"].setText("")
		self["key_yellow"].setText("")
		self["PluginDownloadActions"].setEnabled(False)
		self["actions"].setEnabled(False)
		Processing.instance.setDescription(_("Please wait while the Internet connection is checked..."))
		Processing.instance.showProgress(endless=True)
		self.internetCheckThread = eInternetCheck()
		self.internetCheckThread.callback.get().append(lambda result: self.internetCheckCallback(result, mode))
		self.internetCheckThread.startThread(FEED_SERVER, INTERNET_TIMEOUT, True)

	def internetCheckCallback(self, result, mode):  # 0=Site reachable, 1=DNS error, 2=Other network error, 3=No link, 4=No active adapter.
		# Keep the native check alive until the screen closes or the next check starts, after signal dispatch.
		Processing.instance.hideProgress()
		self["actions"].setEnabled(True)
		self["PluginDownloadActions"].setEnabled(True)
		self["key_green"].setText(_("Download plugins"))
		self["key_yellow"].setText(_("Update plugins"))
		if result == 0:
			self.internetCheckedTime = time()
			self.session.openWithCallback(self.PackageActionClosed, PackageAction, mode)
			if mode == PackageAction.MODE_INSTALL:
				self.firstTime = False
		else:
			text = {
				1: _("Feed server DNS error!"),
				2: _("Feed server access error!"),
				3: _("Network adapter not connected to a network!"),
				4: _("No network adapters enabled/available!")
			}.get(result, _("No Internet connection available!"))
			self.session.open(MessageBox, text=text, type=MessageBox.TYPE_ERROR, timeout=10)

	def isInternetCheckValid(self):
		return self.internetCheckedTime is not None and time() - self.internetCheckedTime < INTERNET_CHECK_VALID

	def openExtensionmanager(self):
		if fileExists(resolveFilename(SCOPE_PLUGINS, "SystemPlugins/SoftwareManager/plugin.py")):
			try:
				from Plugins.SystemPlugins.SoftwareManager.plugin import PluginManager
			except ImportError:
				self.session.open(MessageBox, _("The software management extension is not installed!\nPlease install it."), type=MessageBox.TYPE_INFO, timeout=10)
			else:
				self.session.openWithCallback(self.PackageActionClosed, PluginManager)


class PluginBrowserNew(Screen, ProtectedScreen):
	protectionSections = ("plugin_browser",)

	def __init__(self, session):
		Screen.__init__(self, session)
		ProtectedScreen.__init__(self)
		self.mainlist = []
		self.plugins_pos = []
		self.plugins = []
		self.current = 0
		self.current_page = 0
		if config.misc.plugin_style.value == "grid1":
			self.backgroundPixmap = ""
			self.backgroundColor = "#44000000"
			self.foregroundColor = "#000080ff"
			self.primaryColor = "#282828"
			self.primaryColorLabel = "#DCE1E3"
			self.secondaryColor = "#4e4e4e"
			self.secondaryColorLabel = "#00000000"
		elif config.misc.plugin_style.value == "grid2":
			self.backgroundPixmap = ""
			self.backgroundColor = "#21292A"
			self.foregroundColor = "#000080ff"
			self.primaryColor = "#191F22"
			self.primaryColorLabel = "#DCE1E3"
			self.secondaryColor = "#39474F"
			self.secondaryColorLabel = "#00000000"
		elif config.misc.plugin_style.value == "grid3":
			self.backgroundPixmap = ""
			self.backgroundColor = "#44000000"
			self.foregroundColor = "#000080ff"
			self.primaryColor = "#16000000"
			self.primaryColorLabel = "#00ffffff"
			self.secondaryColor = "#696969"
			self.secondaryColorLabel = "#00000000"
		elif config.misc.plugin_style.value == "grid4":
			if isUHD():
				self.backgroundPixmap = '<ePixmap position="0,0" size="2560,1440" pixmap="skin_default/style4UHD.jpg" scale="1" transparent="1" zPosition="-1" />'
			elif isFullHD():
				self.backgroundPixmap = '<ePixmap position="0,0" size="1920,1080" pixmap="skin_default/style4.jpg" transparent="1" zPosition="-1" />'
			else:
				self.backgroundPixmap = '<ePixmap position="0,0" size="1280,720" pixmap="skin_default/style4hd.jpg" transparent="1" zPosition="-1" />'
			self.backgroundColor = "#44000000"
			self.foregroundColor = "#FFFFFF"
			self.primaryColor = "#000000"
			self.primaryColorLabel = "#00ffffff"
			self.secondaryColor = "#1b3c85"
			self.secondaryColorLabel = "#00ffc000"
		elif config.misc.plugin_style.value == "grid5":
			if isUHD():
				self.backgroundPixmap = '<ePixmap position="0,0" size="2560,1440" pixmap="skin_default/style5UHD.jpg" scale="1" transparent="1" zPosition="-1" />'
			elif isFullHD():
				self.backgroundPixmap = '<ePixmap position="0,0" size="1920,1080" pixmap="skin_default/style5.jpg" transparent="1" zPosition="-1" />'
			else:
				self.backgroundPixmap = '<ePixmap position="0,0" size="1280,720" pixmap="skin_default/style5hd.jpg" transparent="1" zPosition="-1" />'
			self.backgroundColor = "#44000000"
			self.foregroundColor = "#000080ff"
			self.primaryColor = "#000000"
			self.primaryColorLabel = "#00ffffff"
			self.secondaryColor = "#1b3c85"
			self.secondaryColorLabel = "#00ffc000"
		elif config.misc.plugin_style.value == "grid6":
			if isUHD():
				self.backgroundPixmap = '<ePixmap position="0,0" size="2560,1440" pixmap="skin_default/style6UHD.jpg" scale="1" transparent="1" zPosition="-1" />'
			elif isFullHD():
				self.backgroundPixmap = '<ePixmap position="0,0" size="1920,1080" pixmap="skin_default/style6.jpg" transparent="1" zPosition="-1" />'
			else:
				self.backgroundPixmap = '<ePixmap position="0,0" size="1280,720" pixmap="skin_default/style6hd.jpg" transparent="1" zPosition="-1" />'
			self.backgroundColor = "#44000000"
			self.foregroundColor = "#000080ff"
			self.primaryColor = "#451b49"
			self.primaryColorLabel = "#DCE1E3"
			self.secondaryColor = "#725083"
			self.secondaryColorLabel = "#00ffc000"
		else:
			self.backgroundPixmap = ""
			self.backgroundColor = "#44000000"
			self.foregroundColor = "#000080ff"
			self.primaryColor = "#282828"
			self.primaryColorLabel = "#DCE1E3"
			self.secondaryColor = "#4e4e4e"
			self.secondaryColorLabel = "#00000000"
		self.skin = self.buildSkin()
		self.firsttime = True
		self.internetCheckedTime = None
		self.internetCheckThread = None
		self.list = []
		self["list"] = PluginList(self.list)
		self["pages"] = Label()
		self["plugin_description"] = Label()
		self["key_red"] = self["red"] = Label("Remove plugins")
		self["key_green"] = self["green"] = Label("Download plugins")
		self["key_yellow"] = self["yellow"] = Label("Update plugins")

		self["actions"] = ActionMap(["WizardActions", "MenuActions"],
		{
			"ok": self.ok,
			"back": self.close,
			"menu": self.menu,
		})
		self["PluginDownloadActions"] = ActionMap(["ColorActions", "SetupActions", "DirectionActions", "MenuActions"],
		{
			"red": self.delete,
			"green": self.download,
			"yellow": self.update,
			"cancel": self.exit,
			"right": self.keyRight,
			"left": self.keyLeft,
			"up": self.keyUp,
			"down": self.keyDown,
			"moveUp": self.moveUp,
			"moveDown": self.moveDown,
			"ok": self.ok,
			"menu": self.menu,
		}, -1)
		self["NumberActions"] = NumberActionMap(["NumberActions"],
		{
			"1": self.keyNumberGlobal,
			"2": self.keyNumberGlobal,
			"3": self.keyNumberGlobal,
			"4": self.keyNumberGlobal,
			"5": self.keyNumberGlobal,
			"6": self.keyNumberGlobal,
			"7": self.keyNumberGlobal,
			"8": self.keyNumberGlobal,
			"9": self.keyNumberGlobal,
			"0": self.keyNumberGlobal
		})

		self.onLayoutFinish.append(self.setIcons)
		self.onLayoutFinish.append(self.activeBox)
		self.onLayoutFinish.append(self.saveListsize)
		self.onChangedEntry = []
		self.setTitle(_("Plugin browser"))
		if config.pluginfilter.userfeed.value != "https://" and not fileExists("/etc/opkg/user-feed.conf"):
			self.protectedCallback(self.createFeedConfig)()
		self.callLater(self.protectedCallback(self.checkWarnings))
		self.number = 0
		self.nextNumberTimer = eTimer()
		self.nextNumberTimer.callback.append(self.okbuttonClick)
		self.onClose.append(self.closeInternetCheck)

	def closeInternetCheck(self):
		if self.internetCheckThread:
			Processing.instance.hideProgress()
			self.internetCheckThread.callback.get().clear()
			self.internetCheckThread = None

	def keyNumberGlobal(self, number):
		if number == 0 and self.number == 0:
			if len(self.plugins) > 0 and config.misc.pluginbrowser.plugin_order.value != "":
				self.session.openWithCallback(self.setDefaultList, MessageBox, _("Sort plugins list to default?\nWill be close the plugin Browser !"), MessageBox.TYPE_YESNO)
		else:
			self.number = self.number * 10 + number
			if self.number and self.number <= len(self.plugins):
				if number * 10 > len(self.plugins) or self.number >= 10:
					self.okbuttonClick()
				else:
					self.nextNumberTimer.start(1400, True)
			else:
				self.resetNumberKey()

	def okbuttonClick(self):
		if self.number:
			self.current = self.number - 1
			self.activeBox()
			self.resetNumberKey()

	def resetNumberKey(self):
		self.nextNumberTimer.stop()
		self.number = 0

	def setDefaultList(self, answer):
		if answer:
			config.misc.pluginbrowser.plugin_order.value = ""
			config.misc.pluginbrowser.plugin_order.save()
			self.plugins = []
			self.plugins_pos = []
			self.mainlist = []
			self.current = 0
			self.current_page = 0
			self.close()

	def exit(self):
		self.close()

	def saveListsize(self):
		listsize = self["list"].instance.size()
		self.listWidth = listsize.width()
		self.listHeight = listsize.height()

	def buildSkin(self):
		if isUHD():
			# panel backgroundColor
			backgroundColor = self.backgroundColor
			# panel foregroundColor
			foregroundColor = self.foregroundColor
			# panel backgroundPixmap
			backgroundPixmap = self.backgroundPixmap
			# panel position
			posxstart = 67
			posystart = 253
			# panel size
			posxplus = 347
			posyplus = 347
			# plugins icon size
			iconsize = "333,333"
			# screen
			positionx = 0
			positiony = 0
			sizex = 2560
			sizey = 1440
			# Title
			positionx1 = 67
			positiony1 = 16
			sizex1 = 1200
			sizey1 = 133
			font1 = 100
			# sort
			positionx2 = 1600
			positiony2 = 1333
			sizex2 = 1200
			sizey2 = 133
			font2 = 53
			# plugin_description
			positionx3 = 67
			positiony3 = 140
			sizex3 = 1200
			sizey3 = 133
			font3 = 53
			# Time
			positionx4 = 2156
			positiony4 = 16
			sizex4 = 364
			sizey4 = 133
			font4 = 107
			# Date
			positionx5 = 1504
			positiony5 = 140
			sizex5 = 1016
			sizey5 = 67
			font5 = 53
			# pages
			positionx6 = 2133
			positiony6 = 1300
			sizex6 = 293
			sizey6 = 113
			font6 = 53
			# keys eLabel
			eLabelx1 = 89
			eLabely1 = 1420
			eLabelx2 = 524
			eLabely2 = 1420
			eLabelx3 = 959
			eLabely3 = 1420
			eLabelx4 = 1393
			eLabely4 = 1420
			eLabel1ysizex = 400
			eLabel1ysizey = 11
			# keys function
			positionxkey1 = 89
			positionxkey2 = 524
			positionxkey3 = 959
			positionxkey4 = 1393
			positionykey = 1351
			sizekeysx = 400
			sizekeysy = 67
			fontkey = 43
		elif isFullHD():
			# panel backgroundColor
			backgroundColor = self.backgroundColor
			# panel foregroundColor
			foregroundColor = self.foregroundColor
			# panel backgroundPixmap
			backgroundPixmap = self.backgroundPixmap
			# panel position
			posxstart = 50
			posystart = 190
			# panel size
			posxplus = 260
			posyplus = 260
			# plugins icon size
			iconsize = "250,250"
			# screen
			positionx = 0
			positiony = 0
			sizex = 1920
			sizey = 1080
			# Title
			positionx1 = 50
			positiony1 = 12
			sizex1 = 900
			sizey1 = 100
			font1 = 75
			# sort
			positionx2 = 1200
			positiony2 = 1000
			sizex2 = 900
			sizey2 = 100
			font2 = 40
			# plugin_description
			positionx3 = 50
			positiony3 = 105
			sizex3 = 900
			sizey3 = 100
			font3 = 40
			# Time
			positionx4 = 1617
			positiony4 = 12
			sizex4 = 273
			sizey4 = 100
			font4 = 80
			# Date
			positionx5 = 1128
			positiony5 = 105
			sizex5 = 762
			sizey5 = 50
			font5 = 40
			# pages
			positionx6 = 1600
			positiony6 = 975
			sizex6 = 220
			sizey6 = 85
			font6 = 40
			# keys eLabel
			eLabelx1 = 67
			eLabely1 = 1065
			eLabelx2 = 393
			eLabely2 = 1065
			eLabelx3 = 719
			eLabely3 = 1065
			eLabelx4 = 1045
			eLabely4 = 1065
			eLabel1ysizex = 300
			eLabel1ysizey = 8
			# keys function
			positionxkey1 = 67
			positionxkey2 = 393
			positionxkey3 = 719
			positionxkey4 = 1045
			positionykey = 1013
			sizekeysx = 300
			sizekeysy = 50
			fontkey = 32
		else:
			# panel backgroundColor
			backgroundColor = self.backgroundColor
			# panel foregroundColor
			foregroundColor = self.foregroundColor
			# panel backgroundPixmap
			backgroundPixmap = self.backgroundPixmap
			# panel position
			posxstart = 10
			posystart = 110
			# panel size
			posxplus = 180
			posyplus = 190
			# plugins icon size
			iconsize = "150,150"
			# screen
			positionx = 0
			positiony = 0
			sizex = 1280
			sizey = 720
			# Title
			positionx1 = 20
			positiony1 = 12
			sizex1 = 563
			sizey1 = 45
			font1 = 40
			# sort
			positionx2 = 830
			positiony2 = 668
			sizex2 = 220
			sizey2 = 50
			font2 = 25
			# plugin_description
			positionx3 = 20
			positiony3 = 60
			sizex3 = 567
			sizey3 = 32
			font3 = 28
			# Time
			positionx4 = 1000
			positiony4 = 12
			sizex4 = 273
			sizey4 = 100
			font4 = 50
			# Date
			positionx5 = 813
			positiony5 = 60
			sizex5 = 462
			sizey5 = 32
			font5 = 28
			# pages
			positionx6 = 1080
			positiony6 = 655
			sizex6 = 160
			sizey6 = 50
			font6 = 27
			# keys eLabel
			eLabelx1 = 67
			eLabely1 = 712
			eLabelx2 = 293
			eLabely2 = 712
			eLabelx3 = 519
			eLabely3 = 712
			eLabelx4 = 750
			eLabely4 = 712
			eLabel1ysizex = 200
			eLabel1ysizey = 5
			# keys function
			positionxkey1 = 67
			positionxkey2 = 293
			positionxkey3 = 519
			positionxkey4 = 750
			positionykey = 677
			sizekeysx = 200
			sizekeysy = 35
			fontkey = 28
		posx = posxstart
		posy = posystart
		list_dummy = []
		skincontent = ""
		skin = """
  			<screen name="PluginBrowserNew" position="%d,%d" size="%d,%d" flags="wfNoBorder" backgroundColor="%s">
  				%s
  				<eLabel text="Plugin Browser" position="%d,%d" size="%d,%d" font="Regular;%d" foregroundColor="#00ffffff" backgroundColor="#44000000" transparent="1" zPosition="2" />
  				<eLabel text="&lt; Move to Sort &gt;" position="%d,%d" size="%d,%d" font="Regular;%d" foregroundColor="#000080ff" backgroundColor="#44000000" transparent="1" zPosition="2" />
  				<widget name="plugin_description" position="%d,%d" size="%d,%d" font="Regular;%d" foregroundColor="%s" backgroundColor="#44000000" transparent="1" zPosition="2" />
  				<widget source="global.CurrentTime" render="Label" position="%d,%d" size="%d,%d" font="Regular;%d" horizontalAlignment="right" backgroundColor="#44000000" transparent="1" foregroundColor="#00ffffff">
  					<convert type="ClockToText">
  				</convert>
  				</widget>
  				<widget backgroundColor="#44000000" position="%d,%d" size="%d,%d" font="Regular;%d" foregroundColor="#000080ff" horizontalAlignment="right" render="Label" source="global.CurrentTime" transparent="1">
  				<convert type="ClockToText">FullDate</convert>
  				</widget>
  				<widget name="pages" foregroundColor="#000080ff" position="%d,%d" size="%d,%d" font="Regular;%d" zPosition="2" horizontalAlignment="center" verticalAlignment="center" transparent="1" />
  				<eLabel position="%d,%d" size="%d,%d" backgroundColor="#00ff2525" foregroundColor="#00ff2525" zPosition="4"/>
  				<eLabel position="%d,%d" size="%d,%d" backgroundColor="#00389416" foregroundColor="#00389416" zPosition="4"/>
  				<eLabel position="%d,%d" size="%d,%d" backgroundColor="#00bab329" foregroundColor="#00bab329" zPosition="4"/>
  				<widget name="key_red" position="%d,%d" size="%d,%d" font="Regular;%d" zPosition="1" horizontalAlignment="center" verticalAlignment="center" foregroundColor="#00ffffff" backgroundColor="#16000000" transparent="1"/>
  				<widget name="key_green" position="%d,%d" size="%d,%d" font="Regular;%d" zPosition="1" horizontalAlignment="center" verticalAlignment="center" foregroundColor="#00ffffff" backgroundColor="#16000000" transparent="1"/>
  				<widget name="key_yellow" position="%d,%d" size="%d,%d" font="Regular;%d" zPosition="1" horizontalAlignment="center" verticalAlignment="center" foregroundColor="#00ffffff" backgroundColor="#16000000" transparent="1"/>
			""" % (positionx, positiony, sizex, sizey, backgroundColor, backgroundPixmap,
				positionx1, positiony1, sizex1, sizey1, font1,
				positionx2, positiony2, sizex2, sizey2, font2,
				positionx3, positiony3, sizex3, sizey3, font3, foregroundColor,
				positionx4, positiony4, sizex4, sizey4, font4,
				positionx5, positiony5, sizex5, sizey5, font5,
				positionx6, positiony6, sizex6, sizey6, font6,
				eLabelx1, eLabely1, eLabel1ysizex, eLabel1ysizey,
				eLabelx2, eLabely2, eLabel1ysizex, eLabel1ysizey,
				eLabelx3, eLabely3, eLabel1ysizex, eLabel1ysizey,
				positionxkey1, positionykey, sizekeysx, sizekeysy, fontkey,
				positionxkey2, positionykey, sizekeysx, sizekeysy, fontkey,
				positionxkey3, positionykey, sizekeysx, sizekeysy, fontkey)
		count = 0
		pluginlist = plugins.getPlugins(PluginDescriptor.WHERE_PLUGINMENU)[:]
		ordered_plugins = []
		# Apply saved plugin order
		for x in config.misc.pluginbrowser.plugin_order.value.split(","):
			plugin = next((p for p in pluginlist if p.path[24:] == x), None)
			if plugin:
				ordered_plugins.append(plugin)
				pluginlist.remove(plugin)
		ordered_plugins.extend(pluginlist)  # Append remaining plugins not in saved order
		for x, p in enumerate(ordered_plugins):
			x += 1
			count += 1
			if isUHD():
				skincontent += '<widget backgroundColor="' + self.primaryColor + '" name="plugin_' + str(x) + '" position="' + str(posx) + ',' + str(posy) + '" size="' + iconsize + '" />'
				skincontent += '<widget foregroundColor="' + self.primaryColorLabel + '" name="label_' + str(x) + '" position="' + str(posx + 13) + ',' + str(posy + 185) + '" size="293,112" zPosition="3" font="Regular;43" horizontalAlignment="center" verticalAlignment="center" transparent="1" />'
				skincontent += '<widget name="icon_' + str(x) + '" position="' + str(posx + 40) + ',' + str(posy + 53) + '" size="240,107" zPosition="3" alphaTest="on" transparent="1" />'
			elif isFullHD():
				skincontent += '<widget backgroundColor="' + self.primaryColor + '" name="plugin_' + str(x) + '" position="' + str(posx) + ',' + str(posy) + '" size="' + iconsize + '" />'
				skincontent += '<widget foregroundColor="' + self.primaryColorLabel + '" name="label_' + str(x) + '" position="' + str(posx + 10) + ',' + str(posy + 139) + '" size="220,84" zPosition="3" font="Regular;32" horizontalAlignment="center" verticalAlignment="center" transparent="1" />'
				skincontent += '<widget name="icon_' + str(x) + '" position="' + str(posx + 30) + ',' + str(posy + 40) + '" size="180,80" zPosition="3" alphaTest="on" transparent="1" />'
			else:
				skincontent += '<widget backgroundColor="' + self.primaryColor + '" name="plugin_' + str(x) + '" position="' + str(posx) + ',' + str(posy) + '" size="' + iconsize + '" />'
				skincontent += '<widget foregroundColor="' + self.primaryColorLabel + '" name="label_' + str(x) + '" position="' + str(posx) + ',' + str(posy + 20) + '" size="150,65" zPosition="3" font="Regular;22" horizontalAlignment="center" verticalAlignment="center" transparent="1" />'
				skincontent += '<widget  name="icon_' + str(x) + '" position="' + str(posx + 10) + ',' + str(posy + 20) + '" size="150,50" zPosition="3" alphaTest="on" transparent="1" />'
			self.plugins_pos.append((posx, posy))
			self.plugins.append((p.name, p.description, p, p.icon))
			self["plugin_" + str(x)] = Label()
			self["label_" + str(x)] = Label()
			self["icon_" + str(x)] = Pixmap()
			self["label_" + str(x)].setText(p.name)
			posx += posxplus
			list_dummy.append(x)
			if len(list_dummy) == 7:
				list_dummy[:] = []
				posx = posxstart
				posy += posyplus
			if count == 21:
				posx = posxstart
				posy = posystart
				count = 0

		skin += skincontent
		skin += '</screen>'
		self.total_pages = int(math.ceil(float(len(self.plugins)) / 21))
		count = 1
		counting = 1
		list_dummy = []
		for x in range(1, len(self.plugins) + 1):
			if count == 21:
				count += 1
				counting += 1
				list_dummy.append(x)
				self.mainlist.append(list_dummy)
				count = 1
				list_dummy = []
			else:
				count += 1
				counting += 1
				list_dummy.append(x)
				if int(counting) == len(self.plugins) + 1:
					self.mainlist.append(list_dummy)
		return skin

	def createFeedConfig(self):
		if hasattr(self, "opkgComponent") and self.opkgComponent:
		    return

		def createFeedConfigCallback(event, eventData):
			if event == self.opkgComponent.EVENT_CLEAN_ERROR:
				print("[PluginBrowser] Error: There was an issue in the feed update! Please reboot and check the file system for any errors.")
			elif event in (self.opkgComponent.EVENT_DOWNLOAD, self.opkgComponent.EVENT_UPDATED):
				print(f"[PluginBrowser] Feed '{eventData}' {'downloaded' if event == self.opkgComponent.EVENT_DOWNLOAD else 'updated'}.")
			elif event == self.opkgComponent.EVENT_REFRESH_DONE:
				if eventData:
					print(f"[PluginBrowser] Warning: {eventData} feed(s) were unable to be reloaded!")
					self["PluginDownloadActions"].setEnabled(False)
				else:
					print("[PluginBrowser] Feed update completed successfully.")
					self["PluginDownloadActions"].setEnabled(True)
			elif event == self.opkgComponent.EVENT_DONE:
				Processing.instance.hideProgress()
				self["actions"].setEnabled(True)
				self.opkgComponent = None
		fileWriteLine("/etc/opkg/user-feed.conf", f"src/gz user-feeds {config.pluginfilter.userfeed.value}\n", source=MODULE_NAME)
		self.opkgComponent = OpkgComponent()
		self.opkgComponent.addCallback(createFeedConfigCallback)
		self.opkgComponent.runCommand(self.opkgComponent.CMD_CLEAN_REFRESH)
		Processing.instance.setDescription(_("Please wait while feeds are updated..."))
		Processing.instance.showProgress(endless=True)
		self["actions"].setEnabled(False)
		self["PluginDownloadActions"].setEnabled(False)

	def checkWarnings(self):
		if len(plugins.warnings):
			text = _("Some plugins are not available:\n")
			for (pluginname, error) in plugins.warnings:
				text += "%s (%s)\n" % (pluginname, error)
			plugins.resetWarnings()
			self.session.open(MessageBox, text=text, type=MessageBox.TYPE_WARNING)

	def setIcons(self):
		for x, elem in enumerate(self.plugins):
			x += 1
			icon = elem[3] or LoadPixmap(resolveFilename(SCOPE_CURRENT_SKIN, "icons/plugin.png"))
			if self["icon_" + str(x)] and self["icon_" + str(x)].instance:
				self["icon_" + str(x)].instance.setScale(1)
				self["icon_" + str(x)].instance.setPixmap(icon)

	def activeBox(self):
		for index, plugin in enumerate(self.plugins):
			index += 1
			if index == self.current + 1:
				self["plugin_description"].setText(plugin[1])
				pos = self.plugins_pos[self.current]
				if isUHD():
					self["plugin_" + str(index)].instance.resize(eSize(360, 360))
					self["plugin_" + str(index)].instance.move(ePoint(pos[0] - 13, pos[1] - 13))
					self["label_" + str(index)].instance.move(ePoint(pos[0] + 13, pos[1] + 207))
				elif isFullHD():
					self["plugin_" + str(index)].instance.resize(eSize(270, 270))
					self["plugin_" + str(index)].instance.move(ePoint(pos[0] - 10, pos[1] - 10))
					self["label_" + str(index)].instance.move(ePoint(pos[0] + 10, pos[1] + 155))
				else:
					self["plugin_" + str(index)].instance.resize(eSize(190, 190))
					self["plugin_" + str(index)].instance.move(ePoint(pos[0] - 10, pos[1] - 10))
					self["label_" + str(index)].instance.move(ePoint(pos[0] + 5, pos[1] + 110))
				self["plugin_" + str(index)].instance.setBackgroundColor(parseColor(self.secondaryColor))
				self["plugin_" + str(index)].instance.invalidate()
				self["label_" + str(index)].instance.setBackgroundColor(parseColor(self.secondaryColor))
				self["label_" + str(index)].instance.setForegroundColor(parseColor(self.secondaryColorLabel))
			else:
				pos = self.plugins_pos[index - 1]
				if isUHD():
					self["plugin_" + str(index)].instance.resize(eSize(333, 333))
					self["plugin_" + str(index)].instance.move(ePoint(pos[0], pos[1]))
					self["label_" + str(index)].instance.move(ePoint(pos[0] + 13, pos[1] + 185))
				elif isFullHD():
					self["plugin_" + str(index)].instance.resize(eSize(250, 250))
					self["plugin_" + str(index)].instance.move(ePoint(pos[0], pos[1]))
					self["label_" + str(index)].instance.move(ePoint(pos[0] + 10, pos[1] + 139))
				else:
					self["plugin_" + str(index)].instance.resize(eSize(170, 170))
					self["plugin_" + str(index)].instance.move(ePoint(pos[0], pos[1]))
					self["label_" + str(index)].instance.move(ePoint(pos[0] + 10, pos[1] + 90))
				self["plugin_" + str(index)].instance.setBackgroundColor(parseColor(self.primaryColor))
				self["plugin_" + str(index)].instance.invalidate()
				self["label_" + str(index)].instance.setBackgroundColor(parseColor(self.primaryColor))
				self["label_" + str(index)].instance.setForegroundColor(parseColor(self.primaryColorLabel))
		self.selectionChanged()
		self.paint_hide()
		self.currentPage()

	def selectionChanged(self):
		item = self.plugins[self.current] if self.plugins else None
		if item:
			name = item[0]
			desc = item[1] if len(item) > 1 else ""
		else:
			name = "-"
			desc = ""
		for cb in self.onChangedEntry:
			cb(name, desc)

	def ok(self):
		plugin = self.plugins[self.current][2]
		plugin(session=self.session)

	def currentPage(self):
		self['pages'].setText("Page {}/{}".format(self.current_page + 1, self.total_pages))

	def keyRight(self):
		self.move(1, 'forward')

	def keyLeft(self):
		self.move(1, 'backwards')

	def keyDown(self):
		self.move(7, 'forward')

	def keyUp(self):
		self.move(7, 'backwards')

	def moveUp(self):
		self.sort(-1)

	def moveDown(self):
		self.sort(1)

	def sort(self, direction):
		if len(self.plugins) > 1:
			currentIndex = self.current
			swapIndex = (currentIndex + direction) % len(self.plugins)
			# Swap only the plugins, not their positions
			self.plugins[currentIndex], self.plugins[swapIndex] = self.plugins[swapIndex], self.plugins[currentIndex]
			self.current = swapIndex
			# Update labels to reflect new plugin order
			for x, elem in enumerate(self.plugins):
				self["label_" + str(x + 1)].setText(elem[0])
			# Update plugin order configuration
			plugin_order = []
			for x in self.plugins:
				plugin_order.append(x[2].path[24:])
			config.misc.pluginbrowser.plugin_order.value = ",".join(plugin_order)
			config.misc.pluginbrowser.plugin_order.save()
			# Update current_page based on new self.current
			for i in range(self.total_pages):
				if (self.current + 1) in self.mainlist[i]:
					self.current_page = i
					break
			# Refresh the grid display
			self.setIcons()
			self.activeBox()
			self.paint_hide()
			self.currentPage()

	def move(self, step, direction):
		ls = [elem for elem in range(1, len(self.plugins_pos) + 1)]
		if direction == 'backwards':
			self.current -= step
		else:
			self.current += step
		if self.current > (len(ls) - 1):
			self.current = 0
		if self.current < 0:
			self.current = len(ls) - 1
		for i in range(self.total_pages):
			if ls[self.current] in self.mainlist[i]:
				self.current_page = i
		self.activeBox()

	def paint_hide(self):
		for i in range(self.total_pages):
			if i != self.current_page:
				for x in self.mainlist[i]:
					self["plugin_" + str(x)].hide()
					self["label_" + str(x)].hide()
					self['icon_' + str(x)].hide()
			else:
				for x in self.mainlist[i]:
					self["plugin_" + str(x)].show()
					self["label_" + str(x)].show()
					self["icon_" + str(x)].show()

	def updateList(self, showHelp=False):
		self.list = []
		pluginlist = plugins.getPlugins(PluginDescriptor.WHERE_PLUGINMENU)[:]
		for x in config.misc.pluginbrowser.plugin_order.value.split(","):
			plugin = list(plugin for plugin in pluginlist if plugin.path[24:] == x)
			if plugin:
				self.list.append(PluginEntryComponent(plugin[0], self.listWidth))
				pluginlist.remove(plugin[0])
		self.list = self.list + [PluginEntryComponent(plugin, self.listWidth) for plugin in pluginlist]
		if config.misc.menu_show_numbers.value or showHelp:
			for x in enumerate(self.list):
				tmp = list(x[1][1])
				tmp[7] = "%s %s" % (x[0] + 1, tmp[7])
				x[1][1] = tuple(tmp)
		self["list"].l.setList(self.list)

	def showHelp(self):
		if config.misc.menu_show_numbers.value:
			self.help = not self.help
			self.updateList(self.help)

	def menu(self):
		old_style = config.misc.plugin_style.value

		def restartGUICallback(answer):
			if answer:
				self.session.open(TryQuitMainloop, 3)
			else:
				self.close()

		def keyMenuCallback(*args):
			feed_file = "/etc/opkg/user-feed.conf"
			if config.pluginfilter.userfeed.value != "https://":
				current_feed = ""
				if exists(feed_file):
					lines = fileReadLines(feed_file)
					if lines:
					    current_feed = lines[0].split(" ")[-1].strip()
				if config.pluginfilter.userfeed.value != current_feed:
					self.createFeedConfig()
			elif exists(feed_file):
				unlink(feed_file)

			self.checkWarnings()

			new_style = config.misc.plugin_style.value

			if old_style != new_style:
				if old_style == "list" or new_style == "list":
					self.session.openWithCallback(
						restartGUICallback,
						MessageBox,
						_("Restart Enigma2 GUI to apply the new Plugin Browser layout?"),
						MessageBox.TYPE_YESNO
					)
				else:
					self.close()
				return

			self.updateList()

		self.session.openWithCallback(keyMenuCallback, PluginBrowserSetup)

	def delete(self):
		self.session.openWithCallback(self.PackageActionClosed, PackageAction, PackageAction.MODE_REMOVE)

	def download(self):
		if self.isInternetCheckValid():
			self.session.openWithCallback(self.PackageActionClosed, PackageAction, PackageAction.MODE_INSTALL)
			self.firstTime = False
		else:
			self.startInternetCheck(PackageAction.MODE_INSTALL)

	def update(self):
		if self.isInternetCheckValid():
			self.session.openWithCallback(self.PackageActionClosed, PackageAction, PackageAction.MODE_UPDATE)
		else:
			self.startInternetCheck(PackageAction.MODE_UPDATE)

	def PackageActionClosed(self):
		self.checkWarnings()
		self.updateList()

	def startInternetCheck(self, mode):
		self["key_green"].setText("")
		self["key_yellow"].setText("")
		self["PluginDownloadActions"].setEnabled(False)
		self["actions"].setEnabled(False)
		Processing.instance.setDescription(_("Please wait while the Internet connection is checked..."))
		Processing.instance.showProgress(endless=True)
		self.internetCheckThread = eInternetCheck()
		self.internetCheckThread.callback.get().append(lambda result: self.internetCheckCallback(result, mode))
		self.internetCheckThread.startThread(FEED_SERVER, INTERNET_TIMEOUT, True)

	def internetCheckCallback(self, result, mode):  # 0=Site reachable, 1=DNS error, 2=Other network error, 3=No link, 4=No active adapter.
		# Keep the native check alive until the screen closes or the next check starts, after signal dispatch.
		Processing.instance.hideProgress()
		self["actions"].setEnabled(True)
		self["PluginDownloadActions"].setEnabled(True)
		self["key_green"].setText(_("Download plugins"))
		self["key_yellow"].setText(_("Update plugins"))
		if result == 0:
			self.internetCheckedTime = time()
			self.session.openWithCallback(self.PackageActionClosed, PackageAction, mode)
			if mode == PackageAction.MODE_INSTALL:
				self.firstTime = False
		else:
			text = {
				1: _("Feed server DNS error!"),
				2: _("Feed server access error!"),
				3: _("Network adapter not connected to a network!"),
				4: _("No network adapters enabled/available!")
			}.get(result, _("No Internet connection available!"))
			self.session.open(MessageBox, text=text, type=MessageBox.TYPE_ERROR, timeout=10)

	def isInternetCheckValid(self):
		return self.internetCheckedTime is not None and time() - self.internetCheckedTime < INTERNET_CHECK_VALID

	def openExtensionmanager(self):
		if fileExists(resolveFilename(SCOPE_PLUGINS, "SystemPlugins/SoftwareManager/plugin.py")):
			try:
				from Plugins.SystemPlugins.SoftwareManager.plugin import PluginManager
			except ImportError:
				self.session.open(MessageBox, _("The software management extension is not installed!\nPlease install it."), type=MessageBox.TYPE_INFO, timeout=10)
			else:
				self.session.openWithCallback(self.PackageActionClosed, PluginManager)

	def createSummary(self):
		return PluginBrowserSummary


class PackageAction(Screen, NumericalTextInput, ProtectedScreen):
	protectionSections = ("configuration", "packages", "plugin_browser")

	skin = """
	<screen name="PackageAction" title="Plugin Browser Action" position="center,center" size="900,585" resolution="1280,720">
		<widget source="plugins" render="Listbox" position="0,0" size="e,500" scrollbarMode="showOnDemand">
			<convert type="TemplatedMultiContent">
				{
				"template":
					[
					MultiContentEntryPixmapAlphaBlend(pos=(5, 0), size=(60, 50), png=6, flags=BT_SCALE),
					MultiContentEntryText(pos=(70, 0), size=(810, 50), font=0, flags=RT_VALIGN_CENTER, text=2),
					MultiContentEntryText(pos=(70, 2), size=(530, 25), font=1, flags=RT_VALIGN_CENTER, text=3),
					MultiContentEntryText(pos=(610, 2), size=(220, 25), font=1, flags=RT_VALIGN_CENTER, text=5),
					MultiContentEntryText(pos=(70, 28), size=(760, 20), font=2, flags=RT_VALIGN_CENTER, text=4, color=0x00b0b0b0),
					MultiContentEntryPixmapAlphaBlend(pos=(840, 1), size=(48, 48), png=7, flags=BT_SCALE)
					],
				"fonts": [parseFont("Regular;25"), parseFont("Regular;20"), parseFont("Regular;16")],
				"itemHeight": 50
				}
			</convert>
		</widget>
		<widget name="quickselect" position="0,0" size="e,500" font="Regular;100" foregroundColor="#00fff000" halign="center" transparent="1" valign="center" zPosition="+1" />
		<widget name="description" position="0,e-75" size="e,25" font="Regular;20" valign="center" />
		<widget source="key_red" render="Label" position="0,e-40" size="180,40" backgroundColor="key_red" font="Regular;20" foregroundColor="key_text" halign="center" valign="center">
			<convert type="ConditionalShowHide" />
		</widget>
		<widget source="key_green" render="Label" position="190,e-40" size="180,40" backgroundColor="key_green" font="Regular;20" foregroundColor="key_text" halign="center" valign="center">
			<convert type="ConditionalShowHide" />
		</widget>
		<widget source="key_yellow" render="Label" position="380,e-40" size="180,40" backgroundColor="key_yellow" conditional="key_yellow" font="Regular;20" foregroundColor="key_text" halign="center" valign="center">
			<convert type="ConditionalShowHide" />
		</widget>
		<widget source="key_blue" render="Label" position="570,e-40" size="180,40" backgroundColor="key_blue" conditional="key_blue" font="Regular;20" foregroundColor="key_text" halign="center" valign="center">
			<convert type="ConditionalShowHide" />
		</widget>
		<widget source="key_help" render="Label" position="e-90,e-40" size="90,40" backgroundColor="key_back" conditional="key_help" font="Regular;20" foregroundColor="key_text" halign="center" valign="center">
			<convert type="ConditionalShowHide" />
		</widget>
	</screen>"""

	MODE_REMOVE = 0
	MODE_INSTALL = 1
	MODE_UPDATE = 2
	MODE_MANAGE = 3
	MODE_PACKAGE = 4
	MODE_SOFTCAM = 5
	MODE_NAMES = {
		0: "MODE_REMOVE",
		1: "MODE_INSTALL",
		2: "MODE_UPDATE",
		3: "MODE_MANAGE",
		4: "MODE_PACKAGE",
		5: "MODE_SOFTCAM"
	}
	INTERNET_ERROR_TEXTS = {  # 1=DNS error, 2=Other network error, 3=No link, 4=No active adapter.
		1: "Feed server DNS error!",
		2: "Feed server access error!",
		3: "Network adapter not connected to a network!",
		4: "No network adapters enabled/available!"
	}

	@staticmethod
	def getInternetErrorText(result):  # Always English, for logging. Wrap with _() for display.
		return PackageAction.INTERNET_ERROR_TEXTS.get(result, "No Internet connection available!")

	MANAGE_OPTIONS = {
		MODE_MANAGE: (MODE_MANAGE, _("Plugin"), _("Plugins"), _("plugin"), _("plugins"), ENIGMA_PREFIX, PLUGIN_CATEGORIES),
		MODE_PACKAGE: (MODE_PACKAGE, _("Package"), _("Packages"), _("package"), _("packages"), PACKAGE_PREFIX, PLUGIN_CATEGORIES | PACKAGE_CATEGORIES),
		MODE_SOFTCAM: (MODE_SOFTCAM, _("Softcam"), _("Softcams"), _("softcam"), _("softcams"), SOFTCAM_PREFIX, PLUGIN_CATEGORIES),
	}
	DATA_MODE = 0
	DATA_UPPER_SINGULAR = 1
	DATA_UPPER_PLURAL = 2
	DATA_LOWER_SINGULAR = 3
	DATA_LOWER_PLURAL = 4
	DATA_FILTER = 5
	DATA_CATEGORIES = 6

	# Skin template indexes:
	PLUGIN_PACKAGE = 0  # This is the full package name as used in opkg.
	PLUGIN_CATEGORY = 1  # This is only defined for category headings.
	PLUGIN_FORMATTED_CATEGORY = 2  # This is only defined for category headings.
	PLUGIN_NAME = 3  # This is only defined for plugin details and management.
	PLUGIN_DESCRIPTION = 4  # This is only defined for plugin details and management.
	PLUGIN_VERSION = 5  # This is only defined for plugin details and management.
	PLUGIN_LIST_ICON = 6  # This is always defined.
	PLUGIN_STATUS_ICON = 7  # This is only defined for management screens.
	PLUGIN_DISPLAY_CATEGORY = 8  # This is the same as PLUGIN_FORMATTED_CATEGORY but is always available for the summary screen.
	PLUGIN_INSTALLED = 9  # This is only defined for management screens and is not intended for display.
	PLUGIN_UPGRADABLE = 10  # This is only defined for management screens and is not intended for display.
	PLUGIN_NAME_VERSION = 11  # This is the name and the version and only defined for plugin details and management.

	INFO_PACKAGE = 0
	INFO_CATEGORY = 1
	INFO_NAME = 2
	INFO_DESCRIPTION = 3
	INFO_VERSION = 4
	INFO_INSTALLED = 5
	INFO_UPGRADE = 6

	def __init__(self, session, mode=MODE_REMOVE):
		Screen.__init__(self, session, enableHelp=True)
		ProtectedScreen.__init__(self)
		NumericalTextInput.__init__(self, handleTimeout=False, mode="SearchUpper")
		self.skinName = ["PackageAction", "PluginAction"]
		self.modeData = self.MANAGE_OPTIONS.get(mode, self.MANAGE_OPTIONS[self.MODE_MANAGE])
		self.mode = min(mode, self.MODE_MANAGE)
		self.setTitle({
			self.MODE_REMOVE: _("Remove Plugins"),
			self.MODE_INSTALL: _("Install Plugins"),
			self.MODE_UPDATE: _("Update Plugins"),
			self.MODE_MANAGE: _("Manage %s") % self.modeData[self.DATA_UPPER_PLURAL]
		}.get(self.mode, _("Unknown")))
		self.browserTitle = self.getTitle()
		self.searchText = ""
		self.searchAll = False
		self.searchPackages = None
		self.searchLoading = False
		self.searchFailed = False
		self.searchSelection = None
		self.searchCollapsed = set()
		self["plugins"] = List([])
		self["plugins"].onSelectionChanged.append(self.selectionChanged)
		self["quickselect"] = Label()
		self["quickselect"].hide()
		text = _("Getting plugin information. Please wait...") if self.mode == self.MODE_REMOVE else _("Downloading plugin information. Please wait...")
		self.descriptionText = text
		self["description"] = Label(text)
		self["key_red"] = StaticText(_("Close"))
		self["key_green"] = StaticText()
		self["key_yellow"] = StaticText()
		self["key_blue"] = StaticText(_("Search"))
		self["key_menu"] = StaticText(_("MENU"))
		description = {
			self.MODE_REMOVE: _("Plugin Browser Remove Actions"),
			self.MODE_INSTALL: _("Plugin Browser Install Actions"),
			self.MODE_UPDATE: _("Plugin Browser Update Actions"),
			self.MODE_MANAGE: _("%s Browser Manage Actions") % self.modeData[self.DATA_UPPER_SINGULAR]
		}.get(self.mode, _("Unknown"))
		self["actions"] = HelpableActionMap(self, ["SelectCancelActions"], {
			"cancel": (self.keyCancel, _("Close the screen"))
		}, prio=0, description=description)
		buttonHelp = {
			self.MODE_REMOVE: _("Add/Remove highlighted plugin to/from remove list"),
			self.MODE_INSTALL: _("Add/Remove highlighted plugin to/from install list"),
			self.MODE_UPDATE: _("Add/Remove highlighted plugin to/from update list"),
			self.MODE_MANAGE: _("Manage the highlighted %s") % self.modeData[self.DATA_LOWER_SINGULAR]
		}.get(self.mode, _("Unknown"))
		self["selectAction"] = HelpableActionMap(self, ["OkCancelActions"], {
			"ok": (self.keySelect, buttonHelp)
		}, prio=0, description=description)
		buttonHelp = {
			self.MODE_REMOVE: _("Remove the selected plugin / list of plugins"),
			self.MODE_INSTALL: _("Install the selected plugin / list of plugins"),
			self.MODE_UPDATE: _("Update the selected plugin / list of plugins"),
			self.MODE_MANAGE: _("Manage the highlighted %s / list of %s") % (self.modeData[self.DATA_LOWER_SINGULAR], self.modeData[self.DATA_LOWER_PLURAL])
		}.get(self.mode, _("Unknown"))
		self["performAction"] = HelpableActionMap(self, ["ColorActions"], {
			"green": (self.keyGreen, buttonHelp)
		}, prio=0, description=description)
		self["performAction"].setEnabled(False)
		self["logAction"] = HelpableActionMap(self, ["ColorActions"], {
			"yellow": (self.keyShowLog, _("Show the last opkg command's output"))
		}, prio=0, description=description)
		self["logAction"].setEnabled(False)
		self["searchActions"] = HelpableActionMap(self, ["ColorActions", "MenuActions", "ShowVirtualKeyboardActions"], {
			"blue": (self.keySearch, _("Search packages by name or description")),
			"menu": (self.keySearch, _("Search packages by name or description")),
			"showVirtualKeyboard": (self.keySearch, _("Search packages by name or description"))
		}, prio=0, description=description)
		self["navigationActions"] = HelpableActionMap(self, ["NavigationActions", "PreviousNextActions"], {
			"top": (self["plugins"].goTop, _("Move to the first item on the first screen")),
			"pageUp": (self["plugins"].goPageUp, _("Move up a screen")),
			"up": (self["plugins"].goLineUp, _("Move up a line")),
			"first": (self.keyPreviousCategory, _("Move to the previous category in the list")),
			"previous": (self.keyPreviousCategory, _("Move to the previous category in the list")),
			"last": (self.keyNextCategory, _("Move to the next category in the list")),
			"next": (self.keyNextCategory, _("Move to the next category in the list")),
			"down": (self["plugins"].goLineDown, _("Move down a line")),
			"pageDown": (self["plugins"].goPageDown, _("Move down a screen")),
			"bottom": (self["plugins"].goBottom, _("Move to the last item on the last screen"))
		}, prio=0, description=description)
		smsMsg = _("SMS style QuickSelect entry selection")
		self["quickSelectActions"] = HelpableNumberActionMap(self, "NumberActions", {  # Action used by QuickSelect.
			"1": (self.keyNumberGlobal, smsMsg),
			"2": (self.keyNumberGlobal, smsMsg),
			"3": (self.keyNumberGlobal, smsMsg),
			"4": (self.keyNumberGlobal, smsMsg),
			"5": (self.keyNumberGlobal, smsMsg),
			"6": (self.keyNumberGlobal, smsMsg),
			"7": (self.keyNumberGlobal, smsMsg),
			"8": (self.keyNumberGlobal, smsMsg),
			"9": (self.keyNumberGlobal, smsMsg),
			"0": (self.keyNumberGlobal, smsMsg)
		}, prio=0, description=_("QuickSelect Actions"))
		self["quickSelectActions"].setEnabled(False)
		self.expandableIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/plugin_expandable.png"))
		self.expandedIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/plugin_expanded.png"))
		self.verticalIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/plugin_vertical.png"))
		self.installableIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/installable.png"))
		self.installIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/install.png"))
		self.installedIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/installed.png"))
		self.upgradableIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/upgradeable.png"))
		self.removeIcon = LoadPixmap(resolveFilename(SCOPE_GUISKIN, "icons/remove.png"))
		self.kernelVersion = f"-{BoxInfo.getItem('kernel', '')}"
		self.quickSelectTimer = eTimer()  # Initialize QuickSelect timer.
		self.quickSelectTimer.callback.append(self.quickSelectTimeout)
		self.quickSelectTimerType = 0
		self.quickSelectCategory = ""
		self.quickSelect = ""
		self.quickSelectPos = -1
		self.onChangedEntry = []
		self.processing = False
		self.pluginList = []
		self.currentCategory = None
		self.expanded = []
		self.selectedRemoveItems = []
		self.selectedInstallItems = []
		self.selectedUpdateItems = []
		self.pluginsChanged = False
		self.reloadSettings = False
		self.currentBootLogo = None
		self.currentSettings = None
		self.logData = ""
		self.internetCheckThread = None
		self.opkgComponent = OpkgComponent()
		self.opkgComponent.addCallback(self.fetchOpkgDataCallback)
		opkgFilterArguments = [self.modeData[self.DATA_FILTER] % "*"]
		displayExclude = []
		if mode <= self.MODE_MANAGE:
			if config.pluginfilter.kodiaddons.value:
				opkgFilterArguments.append(KODI_ADDON_PREFIX % "*")
			if config.pluginfilter.kernel.value:
				opkgFilterArguments.append(KERNEL_PREFIX % "*")
			displayFilter = []
			for filter in sorted(PLUGIN_CATEGORIES.keys()):
				if filter in ("", "extraopkgpackages", "src"):
					continue
				if getattr(config.pluginfilter, filter).value:
					prefix = (KERNEL_PREFIX % "")[:-1] if filter == "kernel" else (KODI_ADDON_PREFIX % "")[:-1] if filter == "kodiaddons" else self.modeData[self.DATA_FILTER] % filter
					displayFilter.append(prefix)
			self.displayFilter = compile(r"^(%s-)" % "-|".join(displayFilter)) if displayFilter else None
			if not config.pluginfilter.extraopkgpackages.value:
				displayExclude.extend(["-dev", "-dbg", "-doc", "-meta", "-staticdev"])
			if not config.pluginfilter.src.value:
				displayExclude.append("-src")
		else:
			self.displayFilter = compile(r"^(%s-)" % (SOFTCAM_PREFIX % "*")) if mode == self.MODE_SOFTCAM else None
			displayExclude = ["-dev", "-dbg", "-doc", "-meta", "-staticdev", "-src"]
		self.opkgFilterArguments = {"arguments": opkgFilterArguments}
		self.displayExclude = compile(r"(%s)$" % "|".join(displayExclude) if displayExclude else r"^$")
		# print(f"[PluginBrowser] DEBUG: Opkg filter is '{self.opkgFilterArguments}'.")
		# for count, filter in enumerate(displayFilter, start=1):
		# 	print(f"[PluginBrowser] DEBUG: Plugin display filter {count} is '{filter}'.")
		# print("[PluginBrowser] DEBUG: Display filter is '%s'." % (r"^(%s-)" % "-|".join(displayFilter) if displayFilter else r"^$"))
		# for count, exclude in enumerate(displayExclude, start=1):
		# 	print(f"[PluginBrowser] DEBUG: Plugin exclude filter {count} is '{exclude}'.")
		# print("[PluginBrowser] DEBUG: Exclude filter is '%s'." % (r"(%s)$" % "|".join(displayExclude) if displayExclude else r"^$"))
		self.onLayoutFinish.append(self.protectedCallback(self.layoutFinished))
		self.onClose.append(self.closePackageList)

	def closePackageList(self):
		self.quickSelectTimer.stop()
		self.opkgComponent.removeCallback(self.fetchOpkgDataCallback)
		if self.internetCheckThread:
			self.internetCheckThread.callback.get().clear()
			self.internetCheckThread = None

	def layoutFinished(self):
		self["plugins"].enableAutoNavigation(False)
		self.setWaiting(self["description"].getText())
		match self.mode:
			case self.MODE_REMOVE:
				self.opkgComponent.runCommand(self.opkgComponent.CMD_LIST_INSTALLED, self.opkgFilterArguments)
			case self.MODE_INSTALL:
				self.opkgComponent.runCommand(self.opkgComponent.CMD_REFRESH_INSTALLABLE, self.opkgFilterArguments)
			case self.MODE_UPDATE:
				self.opkgComponent.runCommand(self.opkgComponent.CMD_REFRESH_UPDATES, self.opkgFilterArguments)
			case self.MODE_MANAGE:
				self.internetCheckThread = eInternetCheck()
				self.internetCheckThread.callback.get().append(self.internetCheckCallback)
				self.internetCheckThread.startThread(FEED_SERVER, INTERNET_TIMEOUT, True)

	def internetCheckCallback(self, result):  # 0=Site reachable, 1=DNS error, 2=Other network error, 3=No link, 4=No active adapter.
		if result == 0:
			self.opkgComponent.runCommand(self.opkgComponent.CMD_REFRESH_INFO, self.opkgFilterArguments)
		else:
			text = self.getInternetErrorText(result)
			self["description"].setText(_(text))
			print(f"[PluginBrowser] PackageAction Error: {text}")
			self.setWaiting(None)

	def selectionChanged(self):
		label = ""
		self.quickSelectCategory = ""
		current = self["plugins"].getCurrent()
		if current:
			category = current[self.PLUGIN_CATEGORY]
			if not isinstance(category, str):
				label = {
					self.MODE_REMOVE: _("Remove Plugins") if len(self.selectedRemoveItems) > 1 else _("Remove Plugin"),
					self.MODE_INSTALL: _("Install Plugins") if len(self.selectedInstallItems) > 1 else _("Install Plugin"),
					self.MODE_UPDATE: _("Update Plugins") if len(self.selectedUpdateItems) > 1 else _("Update Plugin"),
					self.MODE_MANAGE: (_("Remove %s") if current[self.PLUGIN_INSTALLED] else _("Install %s")) % self.modeData[self.DATA_UPPER_PLURAL]
				}.get(self.mode, _("Unknown"))
			expanded = category not in self.searchCollapsed if self.searchText else category in self.expanded
			self.quickSelectCategory = current[self.PLUGIN_DISPLAY_CATEGORY] if category is None or expanded else ""  # QuickSelect also works in expanded search results.
		# Marked packages remain selected even if a search hides them.
		if self.selectedRemoveItems:
			label = _("Remove Plugins")
		elif self.selectedInstallItems:
			label = _("Install Plugins")
		elif self.selectedUpdateItems:
			label = _("Update Plugins")
		self["quickSelectActions"].setEnabled(bool(self.quickSelectCategory) and not self.processing)
		self["key_green"].setText(label)
		self["performAction"].setEnabled(bool(label) and not self.processing)
		for callback in self.onChangedEntry:
			callback()

	def keyCancel(self):
		if self.searchText and not self.processing:
			self.keySearchCallback("")
			return
		if self.processing:
			self.opkgComponent.stop()
			self.setWaiting(None)
			print("[PluginBrowser] PackageAction Note: User aborted the 'opkg' plugin refresh!")
		else:
			#if self.pluginsChanged:
			#	plugins.readPluginList(resolveFilename(SCOPE_PLUGINS))
			if self.reloadSettings:
				self["description"].setText(_("Reloading bouquets and services."))
				eDVBDB.getInstance().reloadServicelist()
				eDVBDB.getInstance().reloadBouquets()
			pluginComponent.readPluginList(resolveFilename(SCOPE_PLUGINS))
		self.close()

	def keySearch(self):
		if not self.processing:
			self.quickSelectTimeout(force=True)
			self["quickselect"].hide()
			choices = [(_("Search in the current view"), False), (_("Search all packages"), True)]
			if self.searchText:
				choices.append((_("Clear search"), None))
			self.session.openWithCallback(self.keySearchScopeCallback, ChoiceBox, windowTitle=_("Search"), list=choices, selection=int(self.searchAll))

	def keySearchScopeCallback(self, choice):
		if choice and not self.processing:
			if choice[1] is None:
				self.keySearchCallback("")
			else:
				self.session.openWithCallback(lambda text: self.keySearchCallback(text, choice[1]), VirtualKeyBoard, title=choice[0], text=self.searchText)

	def keySearchCallback(self, text, searchAll=None):
		if text is None or self.processing:
			return
		text = text.strip()
		if searchAll is not None:
			self.searchAll = searchAll
		if text and not self.searchText:
			self.searchSelection = self["plugins"].getCurrent()
		self.searchText = text
		self.searchCollapsed.clear()
		if text and self.searchAll and self.searchPackages is None:
			# Read the complete local opkg index once, including categories hidden by the browser filters.
			self.searchLoading = True
			self.searchFailed = False
			self.setWaiting(_("Getting plugin information. Please wait..."))
			command = {
				self.MODE_REMOVE: self.opkgComponent.CMD_LIST_INSTALLED,
				self.MODE_INSTALL: self.opkgComponent.CMD_LIST_INSTALLABLE,
				self.MODE_UPDATE: self.opkgComponent.CMD_LIST_UPDATES,
				self.MODE_MANAGE: self.opkgComponent.CMD_INFO
			}[self.mode]
			self.opkgComponent.runCommand(command, {"arguments": ["*"]})
		else:
			self.displayPluginList(self.pluginList, False)
			self["plugins"].setCurrentIndex(0)
			if not text and self.searchSelection:
				for index, item in enumerate(self["plugins"].getList()):
					if item[:2] == self.searchSelection[:2]:
						self["plugins"].setCurrentIndex(index)
						break
			self.selectionChanged()

	def keySelect(self):
		current = self["plugins"].getCurrent()
		if current:
			category = current[self.PLUGIN_CATEGORY]
			if isinstance(category, str):  # Entry is a category.
				if self.searchText:
					if category in self.searchCollapsed:
						self.searchCollapsed.remove(category)
					else:
						self.searchCollapsed.add(category)
				elif category in self.expanded:
					self.expanded.remove(category)
				else:
					self.expanded.append(category)
			else:
				package = current[self.PLUGIN_PACKAGE]
				if package.startswith("enigma2-plugin-bootlogo-") or package.startswith("enigma2-plugin-settings-") or package.startswith("enigma2-plugin-picons-"):  # Don't use MultiSelect for bootlogo, settings or picons.
					self.selectedRemoveItems = []
					self.selectedInstallItems = []
					self.selectedUpdateItems = []
					self.keyGreen()
					return
				match self.mode:
					case self.MODE_MANAGE:  # Install and remove actions can't be mixed, only support install or remove actions at any one time.
						if current[self.PLUGIN_INSTALLED]:
							if package in self.selectedRemoveItems:
								self.selectedRemoveItems.remove(package)
							else:
								self.selectedRemoveItems.append(package)
							self.selectedInstallItems = []
						else:
							if package in self.selectedInstallItems:
								self.selectedInstallItems.remove(package)
							else:
								self.selectedInstallItems.append(package)
							self.selectedRemoveItems = []
					case self.MODE_REMOVE:
						if package in self.selectedRemoveItems:
							self.selectedRemoveItems.remove(package)
						else:
							self.selectedRemoveItems.append(package)
					case self.MODE_INSTALL:
						if package in self.selectedInstallItems:
							self.selectedInstallItems.remove(package)
						else:
							self.selectedInstallItems.append(package)
					case self.MODE_UPDATE:
						if package in self.selectedUpdateItems:
							self.selectedUpdateItems.remove(package)
						else:
							self.selectedUpdateItems.append(package)
			self.displayPluginList(self.pluginList, False)

	def keyGreen(self):
		def formatSelection(prompt, items):
			if len(items) > 15:
				items = "'\n    '".join(items[0:15])
				items = f"'{items}'\n    ..."
			else:
				items = "'\n    '".join(items)
				items = f"'{items}'"
			return f"{prompt}\n    {items}"

		def storageFailed(failure):
			self.setWaiting(None)
			print(f"[PluginBrowser] Unable to prepare picon storage: {failure.value}")
			self.session.open(MessageBox, _("Unable to prepare picon storage: %s") % failure.value, type=MessageBox.TYPE_ERROR)

		def storageReady(result):
			self.setWaiting(None)
			keyGreenCallback(True, prepared=True)

		def keyGreenCallback(answer, prepared=False):
			if answer and not self.processing and selection == (self.selectedRemoveItems, self.selectedInstallItems, self.selectedUpdateItems):
				location = config.usage.piconInstallLocation.value
				if not prepared and location != "/" and any(x.startswith("enigma2-plugin-picons-") for x in self.selectedInstallItems + self.selectedUpdateItems):
					self.setWaiting(_("Preparing picon storage. Please wait..."))
					deferToThread(piconStorage.prepare, location).addCallbacks(storageReady, storageFailed)
					return
				args = {}
				if self.selectedRemoveItems:
					args["arguments"] = self.selectedRemoveItems
					args["options"] = {"remove": ["--autoremove", "--force-depends"]}
					if self.selectedRemoveItems[0].startswith("bootlogo-"):
						args["options"]["remove"].append("--force-remove")
					# args["debugMode"] = True
					# args["testMode"] = True
					self.opkgComponent.runCommand(self.opkgComponent.CMD_REMOVE, args)
					text = ngettext("Please wait while the plugin is removed.", "Please wait while the plugins are removed.", len(args["arguments"]))
				elif self.selectedInstallItems:
					package = self.selectedInstallItems[0]
					replace = False
					if package.startswith("enigma2-plugin-bootlogo-") and self.currentBootLogo:
						replace = True
						args["options"] = {"remove": ["--autoremove", "--force-depends", "--force-remove"]}
					elif package.startswith("enigma2-plugin-settings-") and self.currentSettings:
						replace = True
						args["options"] = {"remove": ["--autoremove", "--force-depends"]}
					args["arguments"] = self.selectedInstallItems
					# args["debugMode"] = True
					# args["testMode"] = True
					if replace:
						self.opkgComponent.runCommand(self.opkgComponent.CMD_REPLACE, args)
						text = _("Please wait while the plugin is replaced.")
					else:
						self.opkgComponent.runCommand(self.opkgComponent.CMD_INSTALL, args)
						text = ngettext("Please wait while the plugin is installed.", "Please wait while the plugins are installed.", len(args["arguments"]))
					if package.startswith("enigma2-plugin-settings-"):
						self.reloadSettings = True
				elif self.selectedUpdateItems:
					args["arguments"] = self.selectedUpdateItems
					args["options"] = {"install": ["--force-overwrite"]}
					# args["debugMode"] = True
					# args["testMode"] = True
					self.opkgComponent.runCommand(self.opkgComponent.CMD_UPDATE, args)
					text = _("Please wait while the plugin is updated.")
				self.setWaiting(text)
				self.logData = ""
				self.selectedInstallItems = []
				self.selectedRemoveItems = []
				self.selectedUpdateItems = []

		current = self["plugins"].getCurrent()
		if self.selectedRemoveItems:
			text = formatSelection(_("Do you want to remove:"), self.selectedRemoveItems)
			default = False
		elif self.selectedInstallItems:
			text = formatSelection(_("Do you want to install:"), self.selectedInstallItems)
			default = True
		elif self.selectedUpdateItems:
			text = formatSelection(_("Do you want to update:"), self.selectedUpdateItems)
			default = True
		elif current and current[self.PLUGIN_CATEGORY] is None:
			package = current[self.PLUGIN_PACKAGE]
			if self.mode in (self.MODE_REMOVE, self.MODE_MANAGE) and current[self.PLUGIN_INSTALLED]:
				self.selectedRemoveItems = [package]
				text = f"{_('Do you want to remove:')}\n   '{package}'"
				default = False
			elif self.mode in (self.MODE_INSTALL, self.MODE_MANAGE) and not current[self.PLUGIN_INSTALLED]:
				oldPackage = None
				if package.startswith("enigma2-plugin-bootlogo-") and self.currentBootLogo:
					oldPackage = self.currentBootLogo
				elif package.startswith("enigma2-plugin-settings-") and self.currentSettings:
					oldPackage = self.currentSettings
				if oldPackage:
					self.selectedInstallItems = [oldPackage, package]
					text = f"{_('Do you want to replace:')}\n    '{oldPackage}'\nwith:\n    '{package}'"
					default = False
				else:
					self.selectedInstallItems = [package]
					text = f"{_('Do you want to install:')}\n    '{package}'"
					default = True
			elif self.mode == self.MODE_UPDATE and current[self.PLUGIN_UPGRADABLE]:
				self.selectedUpdateItems = [package]
				text = f"{_('Do you want to update:')}\n    '{package}'"
				default = False
			else:
				return
		else:
			return
		# A delayed confirmation is valid only for the action and packages shown in the dialog.
		selection = (self.selectedRemoveItems.copy(), self.selectedInstallItems.copy(), self.selectedUpdateItems.copy())
		if sum(bool(x) for x in selection) == 1:
			self.session.openWithCallback(keyGreenCallback, MessageBox, text=text, default=default, windowTitle=self.getTitle())

	def keyShowLog(self):
		self.session.open(PackageActionLog, self.logData)

	def keyPreviousCategory(self):
		current = self["plugins"].getCurrent()
		if current:
			self["plugins"].goLineUp()
			current = self["plugins"].getCurrent()
			while current[1] is None:
				self["plugins"].goLineUp()
				current = self["plugins"].getCurrent()

	def keyNextCategory(self):
		current = self["plugins"].getCurrent()
		if current:
			self["plugins"].goLineDown()
			current = self["plugins"].getCurrent()
			while current[1] is None:
				self["plugins"].goLineDown()
				current = self["plugins"].getCurrent()

	def fetchOpkgDataCallback(self, event, eventData):
		if self.searchLoading and event in (self.opkgComponent.EVENT_ERROR, self.opkgComponent.EVENT_OPKG_IN_USE, self.opkgComponent.EVENT_COMMAND_ERROR, self.opkgComponent.EVENT_SYNTAX_ERROR):
			self.searchFailed = True
		match event:
			case self.opkgComponent.EVENT_LIST_INSTALLED_DONE | self.opkgComponent.EVENT_LIST_INSTALLABLE_DONE | self.opkgComponent.EVENT_LIST_UPDATES_DONE | self.opkgComponent.EVENT_INFO_DONE:
				# print(f"[PluginBrowser] PackageAction DEBUG: '{self.opkgComponent.getCommandText(self.opkgComponent.command)}' returned event '{self.opkgComponent.getEventText(event)}' with {len(eventData)} parameters.")
				self.processListCallback(eventData)  # The eventData is a list of dictionary items for each package processed.
			# An online update can leave the previous OpkgComponent loaded until the GUI restarts.
			case _ if hasattr(self.opkgComponent, "EVENT_PICON_STORAGE") and event == self.opkgComponent.EVENT_PICON_STORAGE:
				self.session.open(MessageBox, eventData, type=MessageBox.TYPE_ERROR)
			case self.opkgComponent.EVENT_LOG:
				print("[PluginBrowser] PackageAction: Command log data added to log screen.")
				self.logData = f"{self.logData}{eventData}"
			# case self.opkgComponent.EVENT_DOWNLOAD:
			# 	print(f"[PluginBrowser] PackageAction: Downloading package '{eventData}'.")
			# case self.opkgComponent.EVENT_FEED_UPDATED:
			# 	print(f"[PluginBrowser] PackageAction: Updated feed package '{eventData}'.")
			case self.opkgComponent.EVENT_DOWNLOAD | self.opkgComponent.EVENT_FEED_UPDATED | self.opkgComponent.EVENT_REFRESH_DONE:
				pass  # Ignore the feed download and updated messages.
			case self.opkgComponent.EVENT_BOOTLOGO_FOUND:
				print(f"[PluginBrowser] PackageAction: Bootlogo package '{eventData}' found.")
				self.currentBootLogo = eventData
			case self.opkgComponent.EVENT_SETTINGS_FOUND:
				print(f"[PluginBrowser] PackageAction: Settings package '{eventData}' found.")
				self.currentSettings = eventData
			case self.opkgComponent.EVENT_REMOVE:
				# print(f"[PluginBrowser] PackageAction: Removing package '{eventData}'.")
				pass  # Ignore the removed items as they will be in the log.
			case self.opkgComponent.EVENT_INSTALL:
				# print(f"[PluginBrowser] PackageAction: Installing package '{eventData}'.")
				pass  # Ignore the installing items as they will be in the log.
			case self.opkgComponent.EVENT_CONFIGURING:
				# print(f"[PluginBrowser] PackageAction: Configuring package '{eventData}'.")
				pass  # Ignore the configuring items as they will be in the log.
			case self.opkgComponent.EVENT_UPDATE:
				print(f"[PluginBrowser] PackageAction: Updating package '{eventData[0]}' from version {eventData[1]} to version {eventData[2]}.")
			case self.opkgComponent.EVENT_REMOVE_DONE:
				print("[PluginBrowser] PackageAction: Package(s) '%s' removed." % "', '".join(eventData))
				self.nextCommand = self.opkgComponent.CMD_INFO if self.mode == self.MODE_MANAGE else self.opkgComponent.CMD_LIST_INSTALLED
			case self.opkgComponent.EVENT_INSTALL_DONE:
				print("[PluginBrowser] PackageAction: Package(s) '%s' installed." % "', '".join(eventData))
				self.nextCommand = self.opkgComponent.CMD_INFO if self.mode == self.MODE_MANAGE else self.opkgComponent.CMD_LIST_INSTALLABLE
			case self.opkgComponent.EVENT_UPDATE_DONE:
				print("[PluginBrowser] PackageAction: Package(s) '%s' updated." % "', '".join(eventData))
				self.nextCommand = self.opkgComponent.CMD_INFO if self.mode == self.MODE_MANAGE else self.opkgComponent.CMD_LIST_UPDATES
			case self.opkgComponent.EVENT_OPKG_MISMATCH:
				print(f"[PluginBrowser] PackageAction: Command '{eventData[0]}' downloading '{eventData[1]}' returned a mismatch error!  (Got {eventData[2]} bytes, expected {eventData[3]} bytes)")
			case self.opkgComponent.EVENT_CANT_INSTALL:
				print(f"[PluginBrowser] PackageAction: Command '{eventData[0]}' downloading '{eventData[1]}' returned a installation error!")
			case self.opkgComponent.EVENT_NETWORK_ERROR:
				print(f"[PluginBrowser] PackageAction: Command '{eventData[0]}' downloading '{eventData[1]}' returned a network error!  (Wget error {eventData[2]})")
			case self.opkgComponent.EVENT_OPKG_IN_USE:
				print(f"[PluginBrowser] PackageAction Error: Opkg is already running when trying to run command '{eventData[1]}'!  ({self.opkgComponent.getCommandText(eventData[0])})")
			case self.opkgComponent.EVENT_DONE:
				# print(f"[PluginBrowser] PackageAction: Opkg command '{self.opkgComponent.getCommandText(eventData)}' completed.")
				if hasattr(self, "nextCommand"):
					arguments = {"arguments": ["*"]} if self.searchPackages is not None else self.opkgFilterArguments
					self.opkgComponent.runCommand(self.nextCommand, arguments)
					del self.nextCommand
				else:
					if self.searchLoading:  # No list callback was delivered, e.g. opkg was locked. Allow retrying the search.
						self.searchLoading = False
						self.searchText = ""
						self.displayPluginList(self.pluginList, False)
						self.session.open(MessageBox, _("Unable to load package information!"), type=MessageBox.TYPE_ERROR)
					self.setWaiting(None)
					haveLogs = self.logData != ""
					self["logAction"].setEnabled(haveLogs)
					self["key_yellow"].setText(_("Show Log") if haveLogs else "")
			case self.opkgComponent.EVENT_ERROR:
				print(f"[PluginBrowser] PackageAction: Opkg command '{eventData[1]}' error!  ({self.opkgComponent.getCommandText(eventData[0])})")
			case _:
				print(f"[PluginBrowser] PackageAction: Opkg command '{self.opkgComponent.getCommandText(self.opkgComponent.command)}' returned event '{self.opkgComponent.getEventText(event)}'.")

	# Opkg info returns data with any of the possible keys:
	# 	"Package",  "Version",  "Depends",  "Pre-Depends",  "Recommends",  "Suggests",  "Provides",  "Replaces",  "Conflicts",
	# 	"Status",  "Section",  "Essential",  "Architecture",  "Maintainer", "MD5sum",  "Size",  "Filename",  "Conffiles", "Source",
	# 	"Description",  "Installed-Size",  "Installed-Time",  "Tags".  The keys "Installed" and "Update" are added by Opkg.py.
	# Only "Package" is guaranteed to be always be present.
	#
	def getPackageInfo(self, package):
		packageFile = package["Package"]
		if packageFile.startswith("enigma2-plugin-"):
			parts = packageFile.split("-", 3)
			packageCategory = parts[2]
			packageName = parts[3] if len(parts) > 3 else packageFile
		elif packageFile.startswith("kodi-addon-"):
			packageCategory = "kodiaddons"
			packageName = packageFile[11:]
		elif packageFile.startswith("kernel-module-"):
			packageCategory = "kernel"
			packageName = packageFile[14:].replace(self.kernelVersion, "")
		else:
			packageCategory = package.get("Section", "")
			packageCategory = PACKAGE_CATEGORY_MAPPINGS.get(packageCategory, packageCategory)
			packageName = packageFile
		if packageCategory not in PLUGIN_CATEGORIES and packageCategory not in PACKAGE_CATEGORIES:
			packageCategory = ""
		return (packageFile, packageCategory, packageName, package.get("Description", ""), package.get("Version", ""), package.get("Installed", False), "Update" in package)

	def processListCallback(self, packages):
		if self.searchLoading and self.searchFailed:
			return  # Keep the normal list and allow another search after a failed index read.
		allCount = 0
		installCount = 0
		updateCount = 0
		pluginList = []
		packageList = [self.getPackageInfo(package) for package in packages]
		if self.searchLoading or self.searchPackages is not None:
			self.searchPackages = packageList
			self.searchLoading = False
		for data in packageList:
			packageFile = data[self.INFO_PACKAGE]
			# The full search index must not change the normal browser's package/category filters.
			if not any(fnmatchcase(packageFile, pattern) for pattern in self.opkgFilterArguments["arguments"]):
				continue
			if self.modeData[self.DATA_MODE] != self.MODE_PACKAGE and not packageFile.startswith(("enigma2-plugin-", "kodi-addon-", "kernel-module-")):
				continue
			if (self.displayFilter is None or self.displayFilter.search(packageFile)) and self.displayExclude.search(packageFile) is None:
				allCount += 1
				if data[self.INFO_INSTALLED]:
					installCount += 1
				if data[self.INFO_UPGRADE]:
					updateCount += 1
				pluginList.append(data)
		print(f"[PluginBrowser] PackageAction Packages: {len(packages)} returned from opkg, {allCount} matched, {installCount} installed, {updateCount} have updates.")
		installedText = ngettext("%d package installed.", "%d packages installed.", installCount) % installCount
		updateText = ngettext("%d package has an update.", "%d packages have updates.", updateCount) % updateCount
		match self.mode:
			case self.MODE_REMOVE:
				self.descriptionText = installedText
			case self.MODE_INSTALL:
				self.descriptionText = ngettext("%d package installable.", "%d packages installable.", allCount) % allCount
			case self.MODE_UPDATE:
				self.descriptionText = updateText
			case _:
				self.descriptionText = f"{ngettext('%d package found.', '%d packages found.', allCount) % allCount} {installedText} {updateText}"
		self.pluginList = pluginList
		self.displayPluginList(pluginList, True)

	def displayPluginList(self, pluginList, initialLoad):
		current = self["plugins"].getCurrent()
		if self.searchText:
			pattern = self.searchText.casefold()
			if self.searchAll:
				pluginList = self.searchPackages or []
			pluginList = [info for info in pluginList if any(pattern in (info[field] or "").casefold() for field in (self.INFO_PACKAGE, self.INFO_NAME, self.INFO_DESCRIPTION))]
			searchTitle = _("All packages") if self.searchAll else self.browserTitle
			self.setTitle(f"{searchTitle} - {self.searchText}")
			description = ngettext("%d package found.", "%d packages found.", len(pluginList)) % len(pluginList) if pluginList else _("No packages found.")
		else:
			self.setTitle(self.browserTitle)
			description = self.descriptionText
		self["key_blue"].setText(_("Change search") if self.searchText else _("Search"))
		self["key_red"].setText(_("Clear search") if self.searchText else _("Close"))
		removeText = ngettext("%d package marked for remove.", "%d packages marked for remove.", len(self.selectedRemoveItems)) % len(self.selectedRemoveItems) if self.selectedRemoveItems else ""
		installText = ngettext("%d package marked for install.", "%d packages marked for install.", len(self.selectedInstallItems)) % len(self.selectedInstallItems) if self.selectedInstallItems else ""
		updateText = ngettext("%d package marked for update.", "%d packages marked for update.", len(self.selectedUpdateItems)) % len(self.selectedUpdateItems) if self.selectedUpdateItems else ""
		markedText = installText or removeText or updateText
		self["description"].setText(f"{description}\n{markedText}" if markedText else description)
		categoryNames = PLUGIN_CATEGORIES | PACKAGE_CATEGORIES | self.modeData[self.DATA_CATEGORIES]
		categories = {}
		for info in pluginList:
			category = info[self.INFO_CATEGORY]
			if category in categories:
				categories[category].append(info)
			else:
				categories[category] = [info]
		# categoryList = sorted(categories.keys())  # This sorts the categories by their key.
		categoryList = [y[1] for y in sorted([(categoryNames.get(x, _("Unknown Packages")), x) for x in categories.keys()])]  # This sorts the categories by their label.
		count = len(categoryList)
		if initialLoad and not self.searchText:
			autoExpand = 1
			match autoExpand:  # config.pluginBrowser.autoExpand.value
				case 1:
					if count == 1:
						self.expanded.append(categoryList[0])
				case 2:
					self.expanded.append(categoryList[0])
				case 3:
					for category in categoryList:
						self.expanded.append(category)
		plugins = []
		for category in categoryList:
			categoryName = categoryNames.get(category, category)
			expanded = category not in self.searchCollapsed if self.searchText else category in self.expanded
			if expanded:
				plugins.append((category, category, categoryName, None, None, None, self.expandedIcon, None, categoryName, None, None, None))
				for info in sorted(categories[category], key=lambda x: x[self.INFO_PACKAGE]):
					installed = info[self.INFO_INSTALLED]
					icon = self.installedIcon if installed else self.installableIcon
					if installed and info[self.INFO_UPGRADE]:
						icon = self.upgradableIcon
					if info[self.INFO_PACKAGE] in self.selectedInstallItems:
						icon = self.installIcon
					if info[self.INFO_PACKAGE] in self.selectedRemoveItems:
						icon = self.removeIcon
					version = info[self.INFO_VERSION]
					if version.startswith("experimental-"):
						version = f"exp-{version[13:]}"
					version = version.replace("devel", "dev")
					version = version.replace("-git", "+git")
					parts = version.split("+")
					for part in parts[:]:
						if part.startswith("git"):
							parts.remove(part)
					version = "+".join(parts)
					plugins.append((info[self.INFO_PACKAGE], None, None, info[self.INFO_NAME], info[self.INFO_DESCRIPTION], version, self.verticalIcon, icon, categoryName, info[self.INFO_INSTALLED], info[self.INFO_UPGRADE], f"{info[self.INFO_NAME]} ({version})"))
			else:
				plugins.append((category, category, categoryName, None, None, None, self.expandableIcon, None, categoryName, None, None, None))
		self["plugins"].setList(plugins)
		if current:
			for index, item in enumerate(plugins):
				if item[:2] == current[:2]:
					self["plugins"].setCurrentIndex(index)
					break
		self.selectionChanged()

	def setWaiting(self, text):
		if text:
			self.actionMaps = (self["selectAction"].getEnabled(), self["performAction"].getEnabled(), self["logAction"].getEnabled(), self["navigationActions"].getEnabled(), self["quickSelectActions"].getEnabled())
			self["selectAction"].setEnabled(False)
			self["performAction"].setEnabled(False)
			self["logAction"].setEnabled(False)
			self["navigationActions"].setEnabled(False)
			self["quickSelectActions"].setEnabled(False)
			self["searchActions"].setEnabled(False)
			self.processing = True
			Processing.instance.setDescription(text)
			Processing.instance.showProgress(endless=True)
		else:
			Processing.instance.hideProgress()
			self.processing = False
			self["selectAction"].setEnabled(self.actionMaps[0])
			self["performAction"].setEnabled(self.actionMaps[1])
			self["logAction"].setEnabled(self.actionMaps[2])
			self["navigationActions"].setEnabled(self.actionMaps[3])
			self["quickSelectActions"].setEnabled(self.actionMaps[4])
			self["searchActions"].setEnabled(True)
			self.selectionChanged()

	def keyNumberGlobal(self, digit):
		self.quickSelectTimer.stop()
		if self.lastKey != digit:  # Is this a different digit?
			self.nextKey()  # Reset lastKey again so NumericalTextInput triggers its key change.
			self.selectByStart()
			self.quickSelectPos += 1
		char = self.getKey(digit)  # Get char and append to text.
		self.quickSelect = f"{self.quickSelect[:self.quickSelectPos]}{str(char)}"
		self["quickselect"].setText(self.quickSelect)
		self["quickselect"].show()
		self.quickSelectTimerType = 0
		self.quickSelectTimer.start(1000, True)  # Allow 1 second to select the desired character for the QuickSelect text.

	def quickSelectTimeout(self, force=False):
		if not force and self.quickSelectTimerType == 0:
			self.selectByStart()
			self.quickSelectTimerType = 1
			self.quickSelectTimer.start(1500, True)  # Allow 1.5 seconds before reseting the QuickSelect text.
		else:  # Timeout QuickSelect
			self.quickSelectTimer.stop()
			self.quickSelect = ""
			self.quickSelectPos = -1
		self.lastKey = -1  # Finalize current character.

	def selectByStart(self):  # Try to select what was typed so far.
		pluginList = self["plugins"].getList()
		if pluginList and self.quickSelect and self.quickSelectCategory:
			self["quickselect"].hide()
			self["quickselect"].setText("")
			pattern = self.quickSelect.lower()
			for index, item in enumerate(pluginList):
				if item[self.PLUGIN_DISPLAY_CATEGORY] != self.quickSelectCategory:
					continue
				name = item[self.PLUGIN_NAME]
				if name and name.lower().startswith(pattern):  # Select first package name starting with case insensitive QuickSelect text.
					self["plugins"].setCurrentIndex(index)
					break

	def createSummary(self):
		return PackageActionSummary


class PluginAction(PackageAction):
	def __init__(self, session, mode=PackageAction.MODE_REMOVE):
		PackageAction.__init__(self, session, mode=mode)


class PackageActionSummary(ScreenSummary):
	def __init__(self, session, parent):
		ScreenSummary.__init__(self, session, parent=parent)
		self.skinName = ["PackageActionSummary"]
		self["category"] = StaticText()
		self["name"] = StaticText()
		self["description"] = StaticText()
		self.onShow.append(self.addWatcher)
		self.onHide.append(self.removeWatcher)

	def addWatcher(self):
		self.parent.onChangedEntry.append(self.selectionChanged)
		self.parent.selectionChanged()

	def removeWatcher(self):
		self.parent.onChangedEntry.remove(self.selectionChanged)

	def selectionChanged(self):
		current = self.parent["plugins"].getCurrent()
		if current:
			self["category"].setText(current[self.parent.PLUGIN_DISPLAY_CATEGORY])
			self["name"].setText(current[self.parent.PLUGIN_NAME])
			self["description"].setText(current[self.parent.PLUGIN_DESCRIPTION])
		else:
			self["category"].setText("")
			self["name"].setText("")
			self["description"].setText("")


class PackageActionLog(Screen):
	skin = """
	<screen name="PackageActionLog" title="Plugin Action Log" position="center,center" size="950,590" resolution="1280,720">
		<widget name="log" position="0,0" size="e,e-50" font="Regular;20" />
		<widget source="key_red" render="Label" position="0,e-40" size="180,40" backgroundColor="key_red" conditional="key_red" font="Regular;20" foregroundColor="key_text" halign="center" valign="center">
			<convert type="ConditionalShowHide" />
		</widget>
		<widget source="key_help" render="Label" position="e-80,e-40" size="80,40" backgroundColor="key_back" conditional="key_help" font="Regular;20" foregroundColor="key_text" halign="center" valign="center">
			<convert type="ConditionalShowHide" />
		</widget>
	</screen>"""

	def __init__(self, session, logData):
		Screen.__init__(self, session, enableHelp=True)
		self.skinName = ["PackageActionLog", "PluginActionLog"]
		self.setTitle(_("Plugin Action Log"))
		self["log"] = ScrollLabel()
		self["log"].setText(logData)
		self["key_red"] = StaticText(_("Close"))
		self["actions"] = HelpableActionMap(self, ["CancelActions", "NavigationActions"], {
			"cancel": (self.close, _("Close the screen")),
			"top": (self["log"].moveTop, _("Move to the first line / screen")),
			"pageUp": (self["log"].pageUp, _("Move up a screen")),
			"up": (self["log"].moveUp, _("Move up a line")),
			"down": (self["log"].moveDown, _("Move down a line")),
			"pageDown": (self["log"].pageDown, _("Move down a screen")),
			"bottom": (self["log"].moveBottom, _("Move to last line / screen"))
		}, prio=0, description=_("Plugin Action Log Actions"))


class PiconStorage:
	def checkDevice(self, path):
		# Device numbers follow the filesystem, including symlinks and USB multiboot roots.
		from os import major, minor  # These Linux-only functions are unavailable in host tools on Windows.
		device = stat(path).st_dev
		devicePath = realpath(join("/sys/dev/block", f"{major(device)}:{minor(device)}"), strict=True)
		while devicePath.startswith("/sys/devices/"):
			try:
				subsystem = basename(readlink(join(devicePath, "subsystem")))
			except OSError:
				subsystem = ""
			if subsystem == "mmc":
				with open(join(devicePath, "type"), encoding="ascii") as typeFile:
					if typeFile.read().strip() in ("SD", "SDcombo"):
						return
				break
			# libata exposes the port class below ataN, outside the disk's ancestor chain.
			if subsystem in ("usb", "ata_port", "ide", "nvme") or isdir(join(devicePath, "ata_port")):
				return
			devicePath = dirname(devicePath)
		raise ValueError(_("Select a connected disk or SD card for the picons."))

	def checkLocation(self, location):
		self.checkDevice(location)
		space = statvfs(location)
		if space.f_flag & 1 or not space.f_bavail or (space.f_files and not space.f_favail):
			raise ValueError(_("The picon storage device is read-only or full."))

	def prepare(self, location):
		self.checkLocation(location)
		locations = []
		for name in ("picon", "piconlcd"):
			source = join("/", name)
			target = join(realpath(location), name)
			if exists(target) and realpath(source) == realpath(target):
				self.checkLocation(target)
				continue
			if target.startswith(f"{realpath(source)}/"):
				raise ValueError(_("The picon destination must be outside the existing picon directory."))
			if lexists(target) and (exists(source) or not isdir(target)):
				# Never merge or delete another collection while changing the install location.
				raise ValueError(_("The destination '%s' already exists. Choose an empty destination or move the picons manually.") % target)
			if exists(source) and not isdir(source):
				raise ValueError(_("The picon path '%s' is not a directory.") % source)
			locations.append((source, target))
		for source, target in locations:
			self.checkLocation(location)
			if exists(target):
				# Complete a previous move if creating the root link failed (e.g. full flash).
				self.checkLocation(target)
				if islink(source):
					unlink(source)
				symlink(target, source)
				continue
			if islink(source):
				if exists(source):
					copytree(source, target, symlinks=True)
				else:
					makedirs(target, mode=0o755)
				self.checkLocation(target)
				unlink(source)
			elif exists(source):
				# Cross-device move only removes the source after copying succeeds.
				move(source, target)
			else:
				makedirs(target, mode=0o755)
			symlink(target, source)

	def useFlash(self):
		for name in ("picon", "piconlcd"):
			path = join("/", name)
			if islink(path):
				# Keep the external collection intact; only disconnect its link.
				unlink(path)


piconStorage = PiconStorage()


class PluginBrowserSetup(Setup):
	def __init__(self, session):
		try:
			piconStorage.checkDevice("/")
			self.internalFlash = False
		except (OSError, ValueError):
			self.internalFlash = True
		Setup.__init__(self, session, "PluginBrowser")
		self["key_yellow"] = StaticText(_("Reset Feeds"))
		self["actions"] = HelpableActionMap(self, ["ColorActions"], {
			"yellow": (self.keyResetFeeds, _("Reset (clear and reload) the feeds"))
		}, prio=0, description=_("Plugin Browser Actions"))
		self["resetFeedsAction"] = HelpableActionMap(self, ["CancelActions"], {
			"cancel": (self.keyResetFeedsCancel, _("Cancel the Reset Feeds command currently being processed"))
		}, prio=0, description=_("Plugin Browser Actions"))
		self["resetFeedsAction"].setEnabled(False)
		choiceList = [("/", _("Internal flash") if self.internalFlash else _("Current image (/)"))]
		oldLocation = config.usage.piconInstallLocation.savedValue
		for partition in harddiskmanager.getMountedPartitions():
			if partition.device and partition.mountpoint != "/" and partition.fileSystem() in ("ext2", "ext3", "ext4"):
				try:
					piconStorage.checkLocation(partition.mountpoint)
				except (OSError, ValueError):
					continue
				choiceList.append((partition.mountpoint, f"{partition.description} ({partition.mountpoint})"))
		if oldLocation and oldLocation not in [x[0] for x in choiceList]:
			choiceList.append((oldLocation, _("Unavailable: %s") % oldLocation))
		config.usage.piconInstallLocation.setSelectionList(default="/", choices=sorted(choiceList))
		config.usage.piconInstallLocation.value = oldLocation
		self.opkgComponent = OpkgComponent()
		self.opkgComponent.addCallback(self.keyResetFeedsCallback)
		self.cleanError = False
		self.refreshIncomplete = 0

	def selectionChanged(self):
		Setup.selectionChanged(self)
		self.updatePiconFootnote()

	def changedEntry(self):
		Setup.changedEntry(self)
		self.updatePiconFootnote()

	def updatePiconFootnote(self):
		current = self["config"].getCurrent()
		if self.internalFlash and current and current[1] is config.usage.piconInstallLocation and config.usage.piconInstallLocation.value == "/" and not islink("/picon"):
			self.setFootnote(_("Internal flash only allows small picon packages."))

	def keyResetFeeds(self):
		self.suspendAllActionMaps()
		Processing.instance.setDescription(f"{_('Please wait while the feeds are reset (cleared and reloaded)...')}\n\n{_('Warning: Canceling this process will leave the feeds in an incomplete and unusable state!')}")
		Processing.instance.showProgress(endless=True)
		self["actions"].setEnabled(False)
		self["resetFeedsAction"].setEnabled(True)
		self.opkgComponent.runCommand(self.opkgComponent.CMD_CLEAN_REFRESH)

	def keyResetFeedsCallback(self, event, eventData):
		match event:
			case self.opkgComponent.EVENT_CLEAN_ERROR:
				self.cleanError = True
			case self.opkgComponent.EVENT_CLEAN_DONE:
				pass  # Ignore the clean successful message.
			case self.opkgComponent.EVENT_DOWNLOAD | self.opkgComponent.EVENT_FEED_UPDATED:
				pass  # Ignore the feed download and updated messages.
			case self.opkgComponent.EVENT_REFRESH_DONE:
				if eventData:
					self.refreshIncomplete = eventData
			case self.opkgComponent.EVENT_DONE:
				Processing.instance.hideProgress()
				self["resetFeedsAction"].setEnabled(False)
				self["actions"].setEnabled(True)
				self.resumeAllActionMaps()
				if self.cleanError:
					self.session.open(MessageBox, _("Error: There was an issue in the reset of the feeds! Please reboot the %s %s and check the file system for any errors before trying this command again.") % getBoxDisplayName(), type=MessageBox.TYPE_ERROR, title=self.getTitle())
				if self.refreshIncomplete:
					self.session.open(MessageBox, _("Warning: %d feeds were unable to be reloaded!") % self.refreshIncomplete, type=MessageBox.TYPE_WARNING, title=self.getTitle())
			case _:
				print(f"[PluginBrowser] Setup Error: Unexpected opkg event '{self.opkgComponent.getEventText(event)}'!")

	def keyResetFeedsCancel(self):
		self.opkgComponent.stop()
		Processing.instance.hideProgress()
		self["resetFeedsAction"].setEnabled(False)
		self["actions"].setEnabled(True)
		self.resumeAllActionMaps()

	def keySave(self):
		def saveFinished(result):
			Processing.instance.hideProgress()
			self.resumeAllActionMaps()
			Setup.keySave(self)

		def saveFailed(failure):
			Processing.instance.hideProgress()
			self.resumeAllActionMaps()
			print(f"[PluginBrowser] Unable to change picon storage: {failure.value}")
			self.session.open(MessageBox, _("Unable to change the picon storage location: %s") % failure.value, type=MessageBox.TYPE_ERROR)

		location = config.usage.piconInstallLocation.value
		if location != "/" or config.usage.piconInstallLocation.isChanged():
			self.suspendAllActionMaps()
			Processing.instance.setDescription(_("Preparing picon storage. Existing picons will be preserved. Please wait..."))
			Processing.instance.showProgress(endless=True)
			operation = deferToThread(piconStorage.prepare, location) if location != "/" else deferToThread(piconStorage.useFlash)
			operation.addCallbacks(saveFinished, saveFailed)
		else:
			Setup.keySave(self)


if config.misc.plugin_style.value == "grid1" or config.misc.plugin_style.value == "grid2" or config.misc.plugin_style.value == "grid3" or config.misc.plugin_style.value == "grid4" or config.misc.plugin_style.value == "grid5" or config.misc.plugin_style.value == "grid6":
	PluginBrowser = PluginBrowserNew
