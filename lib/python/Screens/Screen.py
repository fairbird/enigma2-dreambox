# -*- coding: utf-8 -*-
from os.path import isfile
from types import CodeType

from enigma import eRCInput, eStack, eTimer, eWindow

from skin import applyAllAttributes, menus, readSkin, screens, setups, variables
from Components.ActionMap import HelpableActionMap
from Components.config import config
from Components.GUIComponent import GUIComponent
from Components.Label import Label
from Components.Pixmap import Pixmap
from Components.Sources.Source import Source
from Components.Sources.StaticText import StaticText
from Tools.CList import CList
from Tools.Directories import SCOPE_GUISKIN, resolveFilename
from Tools.LoadPixmap import LoadPixmap


# The lines marked DEBUG: are proposals for further fixes or improvements.
# Other commented out code is historic and should probably be deleted if it is not going to be used.
#
class Screen(dict):
	NO_SUSPEND = False  # Deprecated feature needed for plugins
	SUSPEND_STOPS = True  # Deprecated feature needed for plugins
	SUSPEND_PAUSES = True  # Deprecated feature needed for plugins
	animationHook = None

	ALLOW_SUSPEND = True
	globalScreen = None

	def __init__(self, session, parent=None, mandatoryWidgets=None, enableHelp=False):
		dict.__init__(self)
		className = self.__class__.__name__
		self.skinName = className
		self.session = session
		self.parent = parent
		self.mandatoryWidgets = mandatoryWidgets
		self.onClose = []
		self.onFirstExecBegin = []
		self.onExecBegin = []
		self.onExecEnd = []
		self.onLayoutFinish = []
		self.onContentChanged = []
		self.onShown = []
		self.onShow = []
		self.onHide = []
		self.activeComponents = []
		self.execing = False
		self.shown = True
		# DEBUG: Variable alreadyShown used in CutListEditor/ui.py and StartKodi/plugin.py...
		# DEBUG: self.alreadyShown = False  # Already shown is false until the screen is really shown (after creation).
		self.alreadyShown = False  # Already shown is false until the screen is really shown (after creation).
		self.renderer = []
		self.helpList = []  # In order to support screens *without* a help, we need the list in every screen. how ironic.
		self.close_on_next_exec = None
		# DEBUG: Variable alreadyShown used in webinterface/src/WebScreens.py...
		# DEBUG: self.standAlone = False  # Stand alone screens (for example web screens) don't care about having or not having focus.
		self.standAlone = False  # Stand alone screens (for example web screens) don't care about having or not having focus.
		self.keyboardMode = None
		self.desktop = None
		self.instance = None
		self.summaries = CList()
		self["Title"] = StaticText()
		self.screenImageGlyph = None
		self.screenImage = self.checkImage(className)  # This is the current screen image name (Pixmap path or Glyph unicode character).
		if self.screenImage:
			self["Image"] = Label() if self.screenImageGlyph else Pixmap()
		self["ScreenPath"] = StaticText()
		self.screenPath = ""  # This is the current screen path without the title.
		self.screenTitle = ""  # This is the current screen title without the path.
		self.ignoreWidgets = []
		self.setImage(className)
		if enableHelp:
			self["helpActions"] = HelpableActionMap(self, ["HelpAction"], {
				# "displayHelp": (self.showHelp, _("Display the context sensitive help screen"))
				"displayHelp": self.showHelp
			}, prio=0, description=_("Help Action"))
			self["key_help"] = StaticText(_("HELP"))

	def __repr__(self):
		return str(type(self))

	def execBegin(self):
		self.active_components = []
		if self.close_on_next_exec is not None:
			tmp = self.close_on_next_exec
			self.close_on_next_exec = None
			self.execing = True
			self.close(*tmp)
		else:
			single = self.onFirstExecBegin
			self.onFirstExecBegin = []
			for method in self.onExecBegin + single:
				method()
				# DEBUG: if not self.standAlone and self.session.current_dialog != self:
				if not self.standAlone and self.session.current_dialog != self:
					return
			# assert self.session is None, "a screen can only exec once per time"
			# self.session = session
			for val in list(self.values()) + self.renderer:
				val.execBegin()
				# DEBUG: if not self.standAlone and self.session.current_dialog != self:
				if not self.standAlone and self.session.current_dialog != self:
					return
				self.active_components.append(val)
			self.execing = True
			for method in self.onShown:
				method()
			if self.instance:
				self.instance.setOSDAutoHideActive(self.execing)

	def execEnd(self):
		if self.instance:
			self.instance.setOSDAutoHideActive(False)
		active_components = self.active_components
		# for (name, val) in self.items():
		self.active_components = []
		for val in active_components:
			val.execEnd()
		# assert self.session is not None, "execEnd on non-execing screen!"
		# self.session = None
		self.execing = False
		for method in self.onExecEnd:
			method()

	def doClose(self):  # Never call this directly - it will be called from the session!
		self.hide()
		for method in self.onClose:
			method()
		# Screen inherits from dict, so remove by identity rather than equal contents.
		allDialogs = getattr(getattr(self, "session", None), "allDialogs", None)
		if allDialogs:
			for index, dialog in enumerate(allDialogs):
				if dialog is self:
					del allDialogs[index]
					break
		del self.helpList  # Fixup circular references.
		self.deleteGUIScreen()
		# First disconnect all render from their sources. We might split this out into
		# a "unskin"-call, but currently we destroy the screen afterwards anyway.
		for val in self.renderer:
			val.disconnectAll()  # Disconnect converter/sources and probably destroy them. Sources will not be destroyed.
		del self.session
		for (name, val) in list(self.items()):
			val.destroy()
			del self[name]
		self.renderer = []
		self.__dict__.clear()  # Really delete all elements now.

	def close(self, *retval):
		if not self.execing:
			self.close_on_next_exec = retval
		else:
			self.session.close(self, *retval)

	def show(self):
		if not (self.shown and self.alreadyShown) and self.instance:
			self.shown = True
			self.alreadyShown = True
			if Screen.animationHook:
				Screen.animationHook(self)
			self.instance.show()
			for method in self.onShow:
				method()
			for val in list(self.values()) + self.renderer:
				if isinstance(val, GUIComponent) or isinstance(val, Source):
					val.onShow()
			for stack in self.stacks:
				if isinstance(stack.instance, eStack):
					stack.instance.show()

	def hide(self):
		if self.shown and self.instance:
			self.shown = False
			self.instance.hide()
			for method in self.onHide:
				method()
			for val in list(self.values()) + self.renderer:
				if isinstance(val, GUIComponent) or isinstance(val, Source):
					val.onHide()
			for stack in self.stacks:
				if isinstance(stack.instance, eStack):
					stack.instance.hide()

	def isAlreadyShown(self):  # Already shown is false until the screen is really shown (after creation).
		return self.alreadyShown

	def getStandAlone(self):  # Stand alone screens (for example web screens) don't care about having or not having focus.
		return self.standAlone

	def setStandAlone(self, val):  # Stand alone screens (for example web screens) don't care about having or not having focus.
		self.standAlone = val

	def getScreenPath(self):
		return self.screenPath

	def checkImage(self, image, source=None):
		screenImage = None
		if image and not isinstance(self, ScreenSummary):  # Ignore Summary Screens:
			self.screenImageGlyph = False
			images = {
				# "screen": screens,
				"menu": menus,
				"setup": setups
			}.get(source, screens)
			defaultImage = images.get("default")
			parentClassName = type(self).__base__.__name__  # Get the parent class name.
			parentImage = images.get(parentClassName) if images is screens and parentClassName != "Screen" else None  # Check if the parent class has a pixmap or glyph.
			screenImage = images.get(image, parentImage or defaultImage)  # Try current class name for the pixmap/glyph, if it exists in the screens list, then try the parent class, finally try the default.
			if screenImage is not None:
				if len(screenImage) > 1:  # Use pixmap image.
					screenImage = resolveFilename(SCOPE_GUISKIN, screenImage)
					msg = f"{'Default' if screenImage == defaultImage and image != 'default' else 'Specified'} {source if source else 'screen'} image for '{image}' is '{screenImage}'"
					if isfile(screenImage):
						print(f"[Screen] {msg}.")
					else:
						print(f"[Screen] Error: {msg} but this is not a file!")
						screenImage = None
				else:  # Use glyph image.
					self.screenImageGlyph = True
		return screenImage

	def setImage(self, image, source=None):
		self.screenImage = self.checkImage(image, source=source)
		if "Image" not in self and self.screenImage:
			self["Image"] = Label() if self.screenImageGlyph else Pixmap()

	def getImage(self):
		return self.screenImage

	image = property(getImage, setImage)

	def setTitle(self, title, showPath=True):
		if isinstance(title, str) and not title.isascii():
			# Titles may include filesystem names with undecodable bytes.
			title = title.encode("UTF-8", errors="replace").decode("UTF-8")
		try:  # This protects against calls to setTitle() before being fully initialised like self.session is accessed *before* being defined.
			self.screenPath = ""
			if self.session.dialog_stack:
				screenclasses = [ds[0].__class__.__name__ for ds in self.session.dialog_stack]
				if "MainMenu" in screenclasses or "Menu" in screenclasses:
					index = screenclasses.index("MainMenu") if "MainMenu" in screenclasses else screenclasses.index("Menu")
					if self.session and len(screenclasses) > index:
						self.screenPath = " > ".join(ds[0].getTitle() for ds in self.session.dialog_stack[index:])
			if self.instance:
				self.instance.setTitle(title)
			self.summaries.setTitle(title)
		except AttributeError:
			pass
		self.screenTitle = title
		if showPath and config.usage.showScreenPath.value == "large" and title:
			screenPath = ""
			screenTitle = "%s > %s" % (self.screenPath, title) if self.screenPath else title
		elif showPath and config.usage.showScreenPath.value == "small":
			screenPath = "%s >" % self.screenPath if self.screenPath else ""
			screenTitle = title
		else:
			screenPath = ""
			screenTitle = title
		self["ScreenPath"].text = screenPath
		self["Title"].text = screenTitle

	def getTitle(self):
		return self.screenTitle

	title = property(getTitle, setTitle)

	def setFocus(self, o):
		self.instance.setFocus(o.instance)

	def callHelpAction(self, *args):
		if args:
			(actionMap, context, action) = args
			actionMap.action(context, action)

	def showHelp(self):
		from Screens.HelpMenu import HelpMenu  # Import needs to be here because of a circular import.
		if hasattr(self, "secondInfoBarScreen"):
			if self.secondInfoBarScreen and self.secondInfoBarScreen.shown:
				self.secondInfoBarScreen.hide()
		self.session.openWithCallback(self.callHelpAction, HelpMenu, self.helpList)

	def setKeyboardModeNone(self):
		rcinput = eRCInput.getInstance()
		rcinput.setKeyboardMode(rcinput.kmNone)

	def setKeyboardModeAscii(self):
		rcinput = eRCInput.getInstance()
		rcinput.setKeyboardMode(rcinput.kmAscii)

	def restoreKeyboardMode(self):
		rcinput = eRCInput.getInstance()
		if self.keyboardMode is not None:
			rcinput.setKeyboardMode(self.keyboardMode)

	def saveKeyboardMode(self):
		rcinput = eRCInput.getInstance()
		self.keyboardMode = rcinput.getKeyboardMode()

	def setDesktop(self, desktop):
		self.desktop = desktop

	def setAnimationMode(self, mode):
		pass

	def getRelatedScreen(self, name):
		if name == "session":
			return self.session.screen
		elif name == "parent":
			return self.parent
		elif name == "global":
			return self.globalScreen
		return None

	def callLater(self, function):
		self.__callLaterTimer = eTimer()
		self.__callLaterTimer.callback.append(function)
		self.__callLaterTimer.start(0, True)

	def screenContentChanged(self):
		for f in self.onContentChanged:
			if not isinstance(f, type(self.close)):
				exec(f, globals(), locals())  # Python 3
			else:
				f()

	def applySkin(self):
		bounds = (self.desktop.size().width(), self.desktop.size().height())
		resolution = bounds
		zPosition = 0
		for (key, val) in self.skinAttributes:
			if key == "ignoreWidgets":
				self.ignoreWidgets = [x.strip() for x in val.split(",")]
			elif key == "resolution":
				resolution = tuple([int(x.strip()) for x in val.split(",")])
			elif key == "zPosition":
				zPosition = int(val)
		if not self.instance:
			self.instance = eWindow(self.desktop, zPosition)
		elif "wfNoBorder" not in [x.strip() for (key, value) in self.skinAttributes if key == "flags" for x in variables.get(value, value).split(",")]:
			self.instance.clearFlag(eWindow.wfNoBorder)  # Reload: the new skin does not set wfNoBorder.
		if "title" not in self.skinAttributes and self.screenTitle:
			self.skinAttributes.append(("title", self.screenTitle))
		else:
			for attribute in self.skinAttributes:
				if attribute[0] == "title":
					self.setTitle(_(attribute[1]))
		self.scale = ((bounds[0], resolution[0]), (bounds[1], resolution[1]))
		applyAllAttributes(self.instance, self.desktop, self.skinAttributes, self.scale)
		self.createGUIScreen(self.instance, self.desktop)

	def createGUIScreen(self, parent, desktop, updateonly=False):
		stacked = []

		def addToStack(widget):
			if hasattr(widget, "stackIndex") and widget.stackIndex != -1:
				stacked.append(widget)
		for widget in self.stacks:
			widget.instance = widget.widget(parent, widget.layout)
			applyAllAttributes(widget.instance, desktop, widget.skinAttributes, self.scale)
			addToStack(widget)
		for val in self.renderer:
			if isinstance(val, GUIComponent):
				if not updateonly:
					val.GUIcreate(parent)
					addToStack(val)
				if not val.applySkin(desktop, self):
					print("[Screen] Warning: Skin is missing renderer '%s' in %s." % (val, str(self)))
		for key in self:
			val = self[key]
			if isinstance(val, GUIComponent):
				if not updateonly:
					val.GUIcreate(parent)
					addToStack(val)
				depr = val.deprecationInfo
				if val.applySkin(desktop, self):
					if depr:
						print("[Screen] WARNING: OBSOLETE COMPONENT '%s' USED IN SKIN. USE '%s' INSTEAD!" % (key, depr[0]))
						print("[Screen] OBSOLETE COMPONENT WILL BE REMOVED %s, PLEASE UPDATE!" % depr[1])
				elif not depr and key not in self.ignoreWidgets:
					try:
						print(f"[Screen] Warning: Skin is missing element '{key}' in {str(self)} item {str(self[key])}.")
					except Exception:
						print(f"[Screen] Warning: Skin is missing element '{key}'.")
		for widget in self.additionalWidgets:
			if not updateonly:
				widget.instance = widget.widget(parent)
				# w.instance.thisown = 0
			applyAllAttributes(widget.instance, desktop, widget.skinAttributes, self.scale)
			addToStack(widget)
		for widget in sorted(stacked, key=lambda x: getattr(x, "stackOrder", 0)):  # Add in skin order, the stack layout depends on it.
			self.stacks[widget.stackIndex].instance.addChild(widget.instance)
		if self.screenImage:
			if self.screenImageGlyph:
				self["Image"].setText(self.screenImage)
			else:
				screenImage = LoadPixmap(self.screenImage)
				self["Image"].instance.setPixmap(screenImage)
		for f in self.onLayoutFinish:
			if not isinstance(f, type(self.close)):
				# exec f in globals(), locals()  # Python 2
				exec(f, globals(), locals())  # Python 3
			else:
				f()

	def deleteGUIScreen(self):
		for (name, val) in self.items():
			if isinstance(val, GUIComponent):
				val.GUIdelete()
				val.skinAttributes = []

	def reloadSkin(self):
		self.deleteGUIScreen()
		if hasattr(self, "additionalWidgets"):
			for widget in self.additionalWidgets:
				if hasattr(widget, "instance") and widget.instance:
					widget.instance.hide()
			self.additionalWidgets = []
		if hasattr(self, "renderer"):
			for renderer in self.renderer:
				# Remove widget callbacks before disconnectAll destroys the renderer state.
				if hasattr(renderer, "instance") and renderer.instance:
					renderer.GUIdelete()
				renderer.disconnectAll()
			self.renderer = []
		self.onLayoutFinish = [x for x in self.onLayoutFinish if not isinstance(x, CodeType)]
		self.onContentChanged = [x for x in self.onContentChanged if not isinstance(x, CodeType)]
		readSkin(self, None, self.skinName, self.desktop)
		self.applySkin()
		for renderer in self.renderer:
			if hasattr(renderer, "instance") and renderer.instance:
				renderer.changed((renderer.CHANGED_DEFAULT,))

	def createSummary(self):
		return None

	def addSummary(self, summary):
		if summary is not None:
			self.summaries.append(summary)

	def removeSummary(self, summary):
		if summary is not None:
			self.summaries.remove(summary)

	# These properties support legacy code that reaches into the internal variables of this class!
	#
	already_shown = property(isAlreadyShown)  # Used in CutListEditor/ui.py.
	stand_alone = property(getStandAlone, setStandAlone)  # Used in webinterface/src/WebScreens.py.


class ScreenSummary(Screen):
	skin = """
	<screen name="ScreenSummary" position="fill" flags="wfNoBorder">
		<widget source="global.CurrentTime" render="Label" position="0,0" size="e,20" font="Regular;16" halign="center" valign="center">
			<convert type="ClockToText">WithSeconds</convert>
		</widget>
		<widget source="Title" render="Label" position="0,25" size="e,45" font="Regular;18" halign="center" valign="center" />
	</screen>"""

	def __init__(self, session, parent):
		Screen.__init__(self, session, parent=parent)
		self["Title"] = StaticText(parent.getTitle())
		skinName = parent.skinName
		if not isinstance(skinName, list):
			skinName = [skinName]
		self.skinName = [f"{x}Summary" for x in skinName]
		className = self.__class__.__name__
		if className != "ScreenSummary" and className not in self.skinName:  # When a summary screen does not have the same name as the parent then add it to the list.
			self.skinName.append(className)
		self.skinName += [f"{x}_summary" for x in skinName]  # DEBUG: Old summary screens currently kept for compatibility.
		self.skinName.append("ScreenSummary")
		self.skin = parent.__dict__.get("skinSummary", self.skin)  # If parent has a "skinSummary" defined, use that as default.
		# skins = "', '".join(self.skinName)
		# print(f"[Screen] DEBUG: Skin names: '{skins}'.")
		# print(f"[Screen] DEBUG: Skin:\n{self.skin}")
