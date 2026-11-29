# -*- coding: utf-8 -*-
from enigma import eListbox, eListboxPythonConfigContent, ePoint, eRCInput, eTimer
from skin import parameters

from Components.ActionMap import HelpableActionMap, HelpableNumberActionMap
from Components.config import ActionKeys, ConfigBoolean, ConfigElement, ConfigInteger, ConfigMacText, ConfigNothing, ConfigNumber, ConfigSelection, ConfigSequence, ConfigService, ConfigText, configfile
from Components.GUIComponent import GUIComponent
from Components.Pixmap import Pixmap
from Components.Sources.Boolean import Boolean
from Components.Sources.StaticText import StaticText
from Components.SystemInfo import getBoxDisplayName
from Screens.ChoiceBox import ChoiceBox
from Screens.MessageBox import MessageBox
from Screens.Standby import QUIT_REBOOT, QUIT_RESTART, TryQuitMainloop
from Screens.VirtualKeyBoard import VirtualKeyBoard
from Tools.BoundFunction import boundFunction


class ConfigList(GUIComponent):
	def __init__(self, list, session=None):
		GUIComponent.__init__(self)
		self.l = eListboxPythonConfigContent()  # noqa: E741
		seperation = parameters.get("ConfigListSeperator", 200)
		self.l.setSeperation(seperation)
		height, space = parameters.get("ConfigListSlider", (17, 0))
		self.l.setSlider(height, space)
		self.timer = eTimer()
		self.list = list
		self.onSelectionChanged = []
		self.current = None
		self.session = session

	def execBegin(self):
		rcinput = eRCInput.getInstance()
		rcinput.setKeyboardMode(rcinput.kmAscii)
		self.timer.callback.append(self.timeout)

	def execEnd(self):
		rcinput = eRCInput.getInstance()
		rcinput.setKeyboardMode(rcinput.kmNone)
		self.timer.stop()
		self.timer.callback.remove(self.timeout)

	def timeout(self):
		self.handleKey(ActionKeys.TIMEOUT)

	def handleKey(self, key, callback=None):
		selection = self.getCurrent(full=False)
		if selection and selection[1].enabled and not selection[1].isReadOnly():
			changed = selection[1].handleKey(key, callback)
			self.invalidateCurrent()
			if key in ActionKeys.NUMBERS:
				self.timer.start(1000, 1)
			return changed
		return False

	def toggle(self):
		self.getCurrent(full=False)[1].toggle()
		self.invalidateCurrent()

	def getCurrent(self, full=True):
		item = self.l.getCurrentSelection()
		if full and item and len(item) > 1 and isinstance(item[0], tuple):
			item = (item[0][0],) + item[1:]
		return item

	def getCurrentIndex(self):
		return self.l.getCurrentSelectionIndex()

	def setCurrentIndex(self, index):
		if self.instance is not None:
			self.instance.moveSelectionTo(index)

	def enableAutoNavigation(self, enabled):
		if self.instance:
			self.instance.enableAutoNavigation(enabled)

	def invalidateCurrent(self):
		self.l.invalidateEntry(self.l.getCurrentSelectionIndex())

	def invalidate(self, entry):
		# When the entry to invalidate does not exist, just ignore the request.
		# This eases up conditional setup screens a lot.
		if entry in self.__list:
			self.l.invalidateEntry(self.__list.index(entry))

	GUI_WIDGET = eListbox

	def isChanged(self):
		for item in self.list:
			if len(item) > 1 and item[1].isChanged():
				return True
		return False

	def selectionEnabled(self, enabled):
		if self.instance is not None:
			self.instance.setSelectionEnable(enabled)

	def selectionChanged(self):
		if isinstance(self.current, tuple) and len(self.current) >= 2:
			self.current[1].onDeselect(self.session)
		self.current = self.getCurrent(full=False)
		if isinstance(self.current, tuple) and len(self.current) >= 2:
			self.current[1].onSelect(self.session)
		else:
			return
		for x in self.onSelectionChanged:
			x()

	def postWidgetCreate(self, instance):
		instance.selectionChanged.get().append(self.selectionChanged)
		instance.setContent(self.l)
		self.instance.setWrapAround(True)

	def preWidgetRemove(self, instance):
		if isinstance(self.current, tuple) and len(self.current) >= 2:
			self.current[1].onDeselect(self.session)
		instance.selectionChanged.get().remove(self.selectionChanged)
		instance.setContent(None)

	def setList(self, configList):
		self.__list = configList
		self.l.setList(self.__list)
		if configList is not None:
			for x in configList:
				assert len(x) < 2 or isinstance(x[1], ConfigElement), "[ConfigList] Error: Entry in ConfigList '%s' must be a ConfigElement!" % str(x[1])

	def getList(self):
		return self.__list

	list = property(getList, setList)

	def goTop(self):
		if self.instance:
			self.instance.goTop()

	def goPageUp(self):
		if self.instance:
			self.instance.goPageUp()

	def goLineUp(self):
		if self.instance:
			self.instance.goLineUp()

	def goLineDown(self):
		if self.instance:
			self.instance.goLineDown()

	def goPageDown(self):
		if self.instance:
			self.instance.goPageDown()

	def goBottom(self):
		if self.instance:
			self.instance.goBottom()

	# Old navigation method names.
	#
	def moveTop(self):
		self.goTop()

	def pageUp(self):
		self.goPageUp()

	def moveUp(self):
		self.goLineUp()

	def moveDown(self):
		self.goLineDown()

	def pageDown(self):
		self.goPageDown()

	def moveBottom(self):
		self.goBottom()


class ConfigListScreen:
	def __init__(self, list, session=None, on_change=None, fullUI=False, allowDefault=False, yellow_button=None, blue_button=None, menu_button=None):
		self.entryChanged = on_change if on_change is not None else lambda: None
		if fullUI:
			if "key_red" not in self:
				self["key_red"] = StaticText(_("Cancel"))
			if "key_green" not in self:
				self["key_green"] = StaticText(_("Save"))
			if "key_yellow" not in self and yellow_button:
				self["key_yellow"] = StaticText(yellow_button.get('text', ''))
				self["key_yellowActions"] = HelpableActionMap(self, ["ColorActions"], {
					"yellow": (yellow_button['function'], yellow_button.get('helptext', yellow_button.get('text', _("Yellow button function")))),
				}, prio=1)
			if "key_blue" not in self and blue_button:
				self["key_blue"] = StaticText(blue_button.get('text', ''))
				self["key_blueActions"] = HelpableActionMap(self, ["ColorActions"], {
					"blue": (blue_button['function'], blue_button.get('helptext', blue_button.get('text', _("Blue button function")))),
				}, prio=1)
			if "key_menu" not in self and menu_button:
				self["key_menu"] = StaticText(menu_button.get('text', ''))
				self["menuConfigActions"] = HelpableActionMap(self, "ConfigListActions", {
					"menu": (menu_button['function'], menu_button.get('helptext', menu_button.get('text', _("Menu button function")))),
				}, prio=1)
			self["fullUIActions"] = HelpableActionMap(self, ["ConfigListActions"], {
				"cancel": (self.keyCancel, _("Cancel any changed settings and exit")),
				"close": (self.closeRecursive, _("Cancel any changed settings and exit all menus")),
				"save": (self.keySave, _("Save all changed settings and exit"))
				}, prio=1)
			self.actionMaps = ["fullUIActions"]
			if allowDefault:
				if "key_yellow" not in self:
					self["key_yellow"] = StaticText(_("Default"))
				self["defaultAction"] = HelpableActionMap(self, ["ConfigListActions", "ColorActions"], {
					"default": (self.keyDefault, _("Reset entries to their default values")),
					"yellow": (self.keyDefault, _("Reset entries to their default values"))
				}, prio=1, description=_("Common Setup Actions"))
				self.actionMaps.append("defaultAction")
		else:
			self.actionMaps = []
		if "key_menu" not in self:
			self["key_menu"] = StaticText(_("MENU"))
		if "key_text" not in self:
			self["key_text"] = StaticText(_("TEXT"))
		if "menuConfigActions" not in self:
			self["menuConfigActions"] = HelpableActionMap(self, "ConfigListActions", {
				"menu": (self.keyMenu, _("Display selection list as a selection menu")),
			}, prio=1)
		self["menuConfigActions"].setEnabled(False if fullUI else True)
		if "HelpWindow" not in self:
			self["HelpWindow"] = Pixmap()
			self["HelpWindow"].hide()
		if "VKeyIcon" not in self:
			self["VKeyIcon"] = Boolean(False)
		self["configActions"] = HelpableActionMap(self, ["ConfigListActions"], {
			"select": (self.keySelect, _("Select, toggle, process or edit the current entry"))
		}, prio=1)
		self["navigationActions"] = HelpableActionMap(self, ["NavigationActions"], {
			"top": (self.keyTop, _("Move to first line / screen")),
			"pageUp": (self.keyPageUp, _("Move up a screen")),
			"up": (self.keyUp, _("Move up a line")),
			"first": (self.keyFirst, _("Jump to first item in list or the start of text")),
			"left": (self.keyLeft, _("Select the previous item in list or move cursor left")),
			"right": (self.keyRight, _("Select the next item in list or move cursor right")),
			"last": (self.keyLast, _("Jump to last item in list or the end of text")),
			"down": (self.keyDown, _("Move down a line")),
			"pageDown": (self.keyPageDown, _("Move down a screen")),
			"bottom": (self.keyBottom, _("Move to last line / screen"))
		}, prio=1)
		self["charConfigActions"] = HelpableNumberActionMap(self, ["NumberActions", "InputAsciiActions"], {
			"1": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"2": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"3": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"4": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"5": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"6": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"7": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"8": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"9": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"0": (self.keyNumberGlobal, _("Number or SMS style data entry")),
			"gotAsciiCode": (self.keyGotAscii, _("Keyboard data entry"))
		}, prio=1)
		self["charConfigActions"].setEnabled(False if fullUI else True)
		self["editConfigActions"] = HelpableActionMap(self, ["TextEditActions"], {
			"backspace": (self.keyBackspace, _("Delete character to left of cursor or select AM times")),
			"delete": (self.keyDelete, _("Delete character under cursor or select PM times")),
			"erase": (self.keyErase, _("Delete all the text")),
			"toggleOverwrite": (self.keyToggle, _("Toggle new text inserts before or overwrites existing text")),
		}, prio=1)
		self["editConfigActions"].setEnabled(False if fullUI else True)
		self["virtualKeyBoardActions"] = HelpableActionMap(self, "VirtualKeyboardActions", {
			"showVirtualKeyboard": (self.keyText, _("Display the virtual keyboard for data entry"))
		}, prio=1)
		self["virtualKeyBoardActions"].setEnabled(False)

		# Temporary support for legacy code and plugins that hasn't yet been updated (next 4 lines).
		self["config_actions"] = DummyActions()
		self["config_actions"].setEnabled = self.dummyConfigActions
		self["VirtualKB"] = DummyActions()
		self["VirtualKB"].setEnabled = self.dummyVKBActions

		self["config"] = ConfigList(list, session=session)
		self.setCancelMessage(None)
		self.setRestartMessage(None)
		self.onChangedEntry = []
		self.onSave = []
		if self.noNativeKeys not in self.onLayoutFinish:
			self.onLayoutFinish.append(self.noNativeKeys)
		if self.handleInputHelpers not in self["config"].onSelectionChanged:
			self["config"].onSelectionChanged.append(self.handleInputHelpers)
		if self.showHelpWindow not in self.onExecBegin:
			self.onExecBegin.append(self.showHelpWindow)
		if self.hideHelpWindow not in self.onExecEnd:
			self.onExecEnd.append(self.hideHelpWindow)

	def suspendAllActionMaps(self):
		self.actionMapStates = []
		for actionMap in self.actionMaps:
			self.actionMapStates.append(self[actionMap].getEnabled())
			self[actionMap].setEnabled(False)

	def resumeAllActionMaps(self):
		if hasattr(self, "actionMapStates"):
			for index, actionMap in enumerate(self.actionMaps):
				self[actionMap].setEnabled(self.actionMapStates[index])

	def setCancelMessage(self, msg):
		self.cancelMsg = _("Really close without saving settings?") if msg is None else msg

	def setRestartMessage(self, msg):
		self.restartMsg = _("Restart GUI now?") if msg is None else msg

	def getCurrentItem(self):
		return self["config"].getCurrent(full=False) and len(self["config"].getCurrent()) > 1 and self["config"].getCurrent()[1] or None

	def getCurrentEntry(self):
		return self["config"].getCurrent() and self["config"].getCurrent()[0] or ""

	def getCurrentValue(self):
		return self["config"].getCurrent(full=False) and len(self["config"].getCurrent()) > 1 and str(self["config"].getCurrent()[1].getText()) or ""

	def getCurrentDescription(self):
		return self["config"].getCurrent(full=False) and len(self["config"].getCurrent()) > 2 and self["config"].getCurrent()[2] or ""

	def changedEntry(self):
		for x in self.onChangedEntry:
			x()

	def noNativeKeys(self):
		self["config"].instance.allowNativeKeys(False)

	def handleInputHelpers(self):
		def showVirtualKeyBoard(state):
			if "key_text" in self or "VKeyIcon" in self:
				self["key_text"].setText(_("TEXT") if state else "")
				self["VKeyIcon"].boolean = state
				self["virtualKeyBoardActions"].setEnabled(state)

		currConfig = self["config"].getCurrent(full=False)
		if currConfig is not None:
			currentConfig = currConfig[1]
			if currentConfig.isReadOnly():
				self["configActions"].setEnabled(False)
				self["navigationActions"].setEnabledAction("first", False)
				self["navigationActions"].setEnabledAction("left", False)
				self["navigationActions"].setEnabledAction("right", False)
				self["navigationActions"].setEnabledAction("last", False)
				self["menuConfigActions"].setEnabled(False)
				self["key_menu"].setText("")
				self["charConfigActions"].setEnabled(False)
				self["editConfigActions"].setEnabled(False)
				showVirtualKeyBoard(False)
			else:
				self["configActions"].setEnabled(True)
				self["navigationActions"].setEnabledAction("first", True)
				self["navigationActions"].setEnabledAction("left", True)
				self["navigationActions"].setEnabledAction("right", True)
				self["navigationActions"].setEnabledAction("last", True)
				if isinstance(currentConfig, (ConfigInteger, ConfigSequence, ConfigText)):
					self["charConfigActions"].setEnabled(True)
					self["editConfigActions"].setEnabled(True)
				else:
					self["charConfigActions"].setEnabled(False)
					self["editConfigActions"].setEnabled(False)
				if isinstance(currentConfig, ConfigSelection):
					self["menuConfigActions"].setEnabled(True)
					self["key_menu"].setText(_("MENU"))
				else:
					self["menuConfigActions"].setEnabled(False)
					self["key_menu"].setText("")
				if isinstance(currentConfig, ConfigText):
					if "HelpWindow" in self and currentConfig.help_window and currentConfig.help_window.instance is not None:
						helpWindowPos = self["HelpWindow"].getPosition()
						currentConfig.help_window.instance.move(ePoint(helpWindowPos[0], helpWindowPos[1]))
					showVirtualKeyBoard(True)
				else:
					showVirtualKeyBoard(False)
				if isinstance(currentConfig, ConfigMacText):
					self["editConfigActions"].setEnabled(False)
					showVirtualKeyBoard(False)
				if isinstance(currentConfig, ConfigNumber):
					showVirtualKeyBoard(False)

	def showHelpWindow(self):
		self.displayHelp(True)

	def hideHelpWindow(self):
		self.displayHelp(False)

	def displayHelp(self, state):
		if "config" in self and "HelpWindow" in self and self["config"].getCurrent() is not None and len(self["config"].getCurrent()) > 1:
			currConf = self["config"].getCurrent(full=False)[1]
			if isinstance(currConf, (ConfigText, ConfigMacText)) and currConf.help_window is not None and currConf.help_window.instance is not None:
				if state:
					currConf.help_window.show()
				else:
					currConf.help_window.hide()

	def keyMenu(self):
		def keyMenuCallback(answer):
			if answer:
				prev = str(self.getCurrentValue())
				self["config"].getCurrent(full=False)[1].setValue(answer[1])
				self["config"].invalidateCurrent()
				if answer[1] != prev:
					self.entryChanged()

		currConfig = self["config"].getCurrent()
		if currConfig and currConfig[1].enabled and hasattr(currConfig[1], "description"):
			self.session.openWithCallback(keyMenuCallback, ChoiceBox, title=currConfig[0], list=list(zip(currConfig[1].description, currConfig[1].choices)), selection=currConfig[1].getIndex(), keys=[])

	def keySelect(self):
		currentItem = self.getCurrentItem()
		if currentItem and not currentItem.isReadOnly():
			if isinstance(currentItem, ConfigService):
				def serviceSelected(service=None):
					if service is not None and service.valid():
						currentItem.value = service.toString()
						self["config"].invalidateCurrent()
						self.entryChanged()

				from Screens.ChannelSelection import SimpleChannelSelection
				self.session.openWithCallback(serviceSelected, SimpleChannelSelection, _("Select a service"))
			elif isinstance(currentItem, ConfigBoolean):
				self.keyToggle()
			elif isinstance(currentItem, ConfigSelection):
				self.keyMenu()
			elif isinstance(currentItem, ConfigText) and not isinstance(currentItem, (ConfigMacText, ConfigNumber)):
				self.keyText()
			else:
				self["config"].handleKey(ActionKeys.SELECT, self.entryChanged)

	def keyOK(self):  # This is the deprecated version of keySelect!
		self.keySelect()

	def keyText(self):
		self.session.openWithCallback(self.keyTextCallback, VirtualKeyBoard, title=self.getCurrentEntry(), text=str(self.getCurrentValue()))

	def keyTextCallback(self, callback=None):
		if callback is not None:
			prev = str(self.getCurrentValue())
			self["config"].getCurrent(full=False)[1].setValue(callback)
			self["config"].invalidateCurrent()
			if callback != prev:
				self.entryChanged()

	def keySelection(self):
		currConfig = self["config"].getCurrent()
		if currConfig and currConfig[1].enabled and hasattr(currConfig[1], "description") and len(currConfig[1].choices.choices) > 1:
			self.session.openWithCallback(
				self.keySelectionCallback, ChoiceBox, title=currConfig[0],
				list=list(zip(currConfig[1].description, currConfig[1].choices)),
				selection=currConfig[1].getIndex(),
				keys=[]
			)

	def keySelectionCallback(self, answer):
		if answer:
			prev = str(self.getCurrentValue())
			self["config"].getCurrent()[1].value = answer[1]
			self["config"].invalidateCurrent()
			if answer[1] != prev:
				self.entryChanged()

	def keyTop(self):
		self["config"].moveTop()

	def keyPageUp(self):
		self["config"].pageUp()

	def keyUp(self):
		self["config"].moveUp()

	def keyFirst(self):
		self["config"].handleKey(ActionKeys.FIRST, self.entryChanged)

	def keyLeft(self):
		self["config"].handleKey(ActionKeys.LEFT, self.entryChanged)

	def keyRight(self):
		self["config"].handleKey(ActionKeys.RIGHT, self.entryChanged)

	def keyLast(self):
		self["config"].handleKey(ActionKeys.LAST, self.entryChanged)

	def keyDown(self):
		self["config"].moveDown()

	def keyPageDown(self):
		self["config"].pageDown()

	def keyBottom(self):
		self["config"].moveBottom()

	def keyBackspace(self):
		self["config"].handleKey(ActionKeys.BACKSPACE, self.entryChanged)

	def keyDelete(self):
		self["config"].handleKey(ActionKeys.DELETE, self.entryChanged)

	def keyErase(self):
		self["config"].handleKey(ActionKeys.ERASE, self.entryChanged)

	def keyToggle(self):
		self["config"].handleKey(ActionKeys.TOGGLE, self.entryChanged)

	def keyGotAscii(self):
		self["config"].handleKey(ActionKeys.ASCII, self.entryChanged)

	def keyNumberGlobal(self, number):
		self["config"].handleKey(ActionKeys.NUMBER_0 + number, self.entryChanged)

	def keySave(self):
		for notifier in self.onSave:
			notifier()
		quitData = self.saveAll()
		if quitData:
			self.session.openWithCallback(boundFunction(self.restartConfirm, quitValue=quitData[0]), MessageBox, quitData[1], default=True, type=MessageBox.TYPE_YESNO)
		else:
			self.close()

	def restartConfirm(self, result, quitValue=QUIT_RESTART):
		if result:
			self.session.open(TryQuitMainloop, retvalue=quitValue)
			self.close()

	def saveAll(self):
		quitData = ()
		for item in self["config"].list:
			if len(item) > 1:
				if item[1].isChanged():
					itemText = item[0][0] if isinstance(item[0], tuple) else item[0]
					if itemText.endswith("*"):
						quitData = (QUIT_RESTART, _("Restart GUI now?"))
					elif itemText.endswith("#"):
						quitData = (QUIT_REBOOT, _("Reboot %s %s now?") % getBoxDisplayName())
				item[1].save()
		configfile.save()
		return quitData

	def addSaveNotifier(self, notifier):
		if callable(notifier):
			self.onSave.append(notifier)
		else:
			raise TypeError("[ConfigList] Error: Notifier must be callable!")

	def removeSaveNotifier(self, notifier):
		while notifier in self.onSave:
			self.onSave.remove(notifier)

	def clearSaveNotifiers(self):
		self.onSave = []

	def keyCancel(self):
		self.closeConfigList(())

	def closeRecursive(self):
		self.closeConfigList((True,))

	def closeConfigList(self, closeParameters=()):
		self.closeParameters = closeParameters
		if self["config"].isChanged():
			self.session.openWithCallback(self.cancelConfirm, MessageBox, self.cancelMsg, default=False, type=MessageBox.TYPE_YESNO)
		else:
			self.cancelConfirmed()

	def cancelConfirm(self, result):
		if not result:
			return

		for item in self["config"].list:
			if len(item) > 1:
				item[1].cancel()
		if not hasattr(self, "closeParameters"):
			self.closeParameters = ()
		self.cancelConfirmed()

	def cancelConfirmed(self):  # This method allows sub classes to hook on the final decision to cancel changes.
		self.close(*self.closeParameters)

	def createSummary(self):  # This should not be required if ConfigList is invoked via Setup (as it should).
		from Screens.Setup import SetupSummary
		return SetupSummary

	def run(self):  # Allow ConfigList based screens to be processed from the Wizard.
		self.keySave()

	def dummyConfigActions(self, value):  # Temporary support for legacy code and plugins that hasn't yet been updated.
		self["configActions"].setEnabled(value)
		self["navigationActions"].setEnabled(value)
		self["menuConfigActions"].setEnabled(value)
		self["editConfigActions"].setEnabled(value)

	def dummyVKBActions(self, value):  # Temporary support for legacy code and plugins that hasn't yet been updated.
		self["virtualKeyBoardActions"].setEnabled(value)


class DummyActions:  # Temporary support for legacy code and plugins that hasn't yet been updated.
	def setEnabled(self, enabled):
		pass

	def destroy(self):
		pass

	def execBegin(self):
		pass

	def execEnd(self):
		pass
