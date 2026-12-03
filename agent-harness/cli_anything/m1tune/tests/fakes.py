"""In-memory stand-in for the M1 Tune COM object model, for unit tests only.

It mirrors exactly the members SampleAPI.cs uses, so the unit tests check that
the CLI calls the API the way MoTeC's sample does. It is NOT a simulator of
M1 Tune behaviour and is never used outside tests.
"""

from __future__ import annotations


class Coll:
    def __init__(self, items=None, by_name=None):
        self._items = list(items or [])
        self._by_name = dict(by_name or {})

    @property
    def Count(self):
        return len(self._items) if self._items or not self._by_name else len(self._by_name)

    def __getitem__(self, k):
        if isinstance(k, str):
            return self._by_name.get(k)
        return self._items[k]


class Layer:
    def __init__(self, value):
        self.Value = value

    @property
    def DisplayValue(self):
        return f"{self.Value:g}" if isinstance(self.Value, float) else str(self.Value)


class Site:
    def __init__(self, device, display=None):
        self.Device = Layer(device)
        self.Display = Layer(device if display is None else display)


class Enumerator:
    def __init__(self, value, name):
        self.Value, self.DisplayName = value, name


class Enumeration(Coll):
    def __init__(self, name, items):
        super().__init__([Enumerator(v, n) for v, n in items])
        self.Name = name

    @property
    def EnumeratorByDisplayName(self):
        return {e.DisplayName: e for e in self._items}


class Parameter:
    def __init__(self, value, enum=None):
        self.Site = Site(value)
        self.Enumeration = enum
        self.ReadOnly = False
        self.DataType = "f32"


class Shape:
    def __init__(self, values, unit=""):
        self.Enabled = True
        self.Values = list(values)
        self.Unit = unit


class AxisSites:
    def __init__(self, axis):
        self.axis = axis

    def __getitem__(self, i):
        return Site(self.axis.Shape.Values[i])


class Axis:
    def __init__(self, name, values, unit=""):
        self.DisplayName = name
        self.Shape = Shape(values, unit)
        self.ReadOnly = False
        self.Visible = True
        self.DataType = "f32"
        self.Enumeration = None
        self.MaxSites = 32

    @property
    def Enabled(self):
        return self.Shape.Enabled

    @property
    def UsedSites(self):
        return len(self.Shape.Values) if self.Shape.Enabled else 0

    @property
    def Site(self):
        return AxisSites(self)


class TableSites:
    def __init__(self, table):
        self.t = table

    def __getitem__(self, idx):
        return self.t.cells[idx]


class Table:
    def __init__(self, name, x, y=None, z=None, fill=0.0):
        self.DisplayName = name
        self.ReadOnly = False
        self.Visible = True
        self.DataType = "f32"
        self.Enumeration = None
        self.XAxis, self.YAxis, self.ZAxis = x, y, z
        self.reshape_calls = []
        self._rebuild(fill)

    def _n(self, ax):
        return max(1, ax.UsedSites) if ax is not None and ax.Enabled else 1

    def _rebuild(self, fill):
        nx, ny, nz = self._n(self.XAxis), self._n(self.YAxis), self._n(self.ZAxis)
        self.cells = {(x, y, z): Site(fill + x + 10 * y + 100 * z)
                      for x in range(nx) for y in range(ny) for z in range(nz)}

    @property
    def Site(self):
        return TableSites(self)

    def ReShape(self, xs, ys, zs, interpolate):
        self.reshape_calls.append((xs, ys, zs, interpolate))
        for ax, s in ((self.XAxis, xs), (self.YAxis, ys), (self.ZAxis, zs)):
            if ax is not None and s is not None:
                ax.Shape = s
        self._rebuild(0.0)


class DAQValue:
    def __init__(self, name, value, unit):
        self.DisplayName, self.DisplayValue, self.DisplayUnit = name, value, unit


class DAQ:
    def __init__(self, channels):
        self.channels = channels  # dotted name -> DAQValue
        self.Time = 5e6

    def GetRealTimeValueAll(self):
        return list(self.channels.values())

    def GetRealTimeValue(self, names):
        vals = [self.channels.get(n) for n in names]
        return None if any(v is None for v in vals) else vals

    def GetValue(self, names, us):
        return self.GetRealTimeValue(names)


class Package:
    def __init__(self, name, main=True):
        self.Name = name
        self.IsMain = main
        self.Connected = False
        self.saved = 0
        self.sent_to = []
        self.Parameters = Coll(by_name={
            "Inlet Air Temperature Sensor Default": Parameter(35.0),
            "ADR CAN Bus": Parameter(0, Enumeration("CAN Bus", [(0, "Not In Use"), (1, "CAN Bus 1"),
                                                                 (2, "CAN Bus 2")])),
        })
        self.Tables = Coll(by_name={
            "Engine Efficiency": Table("Engine Efficiency",
                                       Axis("Engine Speed", [0, 500, 5000], "rpm"),
                                       Axis("Manifold Pressure", [30, 70, 90, 110], "kPa")),
            "Translation 1D": Table("Translation 1D", Axis("Voltage", [1, 2, 3], "V")),
        })
        self.DAQ = DAQ({"ECU.Uptime": DAQValue("ECU Uptime", "12.5", "s"),
                        "Engine.Speed": DAQValue("Engine Speed", "850", "rpm")})

    def Save(self):
        self.saved += 1
        return True

    def SaveAs(self, name, comment):
        self.saved_as = (name, comment)
        return True

    def Send(self, serial):
        self.sent_to.append(serial)
        return True


class Packages(Coll):
    def __init__(self, app):
        super().__init__([])
        self.app = app

    def Load(self, path, flag):
        self._items = [Package(path)]

    def AddCompare(self, path):
        self._items.append(Package(path, main=False))

    def CloseComparePackages(self):
        self._items = [p for p in self._items if p.IsMain]


class Device:
    def __init__(self, serial):
        self.Serial = serial


class Devices(Coll):
    def __init__(self, app, serials):
        super().__init__([Device(s) for s in serials])
        self.app = app

    def Connect(self, serial):
        if not self.app.Packages._items:
            self.app.Packages.Load(f"ECU-{serial}", False)
        self.app.Packages._items[0].Connected = True

    def RetrieveLogData(self, serial):
        self.app.log_requested = serial


class PkgInfo:
    def __init__(self, fn, comment, hw):
        self.FileName, self.Comment, self.Hardware = fn, comment, hw
        self.VehicleId, self.SerialNumber = "car", 1234
        self.FirmwareVersionName, self.FirmwareVersion = "February 2026", "01.01.0115"
        self.ModifiedDateTime = self.ImportedDateTime = "2026-10-23"


class Recent:
    def __init__(self, path):
        self.Path = path


class AutoLogin:
    def __init__(self):
        self.Enabled = False
        self.calls = []

    def SetLoginPassword(self, u, p):
        self.calls.append(("password", u, p))

    def SetLoginKey(self, u, k):
        self.calls.append(("key", u, k))

    def SetAutoLoginName(self, u):
        self.calls.append(("name", u))


class App:
    def __init__(self, activated=True, serials=(2851,)):
        self.activated = activated
        self.Visible = False
        self.Packages = Packages(self)
        self.Devices = Devices(self, serials)
        self.InstalledPackages = Coll([PkgInfo("C:/p/a.m1pkg", "Base v5", "M150"),
                                       PkgInfo("C:/p/b.m1pkg", "Brazil Stockcar LT1", "M142")])
        self.RecentPackages = Coll([Recent("C:/p/b.m1pkg"), Recent("C:/p/a.m1pkg")])
        self.RecentWorkspaces = Coll([Recent("C:/ws/MoTeC General")])
        self.AutoLoginManager = AutoLogin()
        self.exited = False
        self.loaded_workspace = None

    def IsActivated(self):
        return self.activated

    def WorkspaceLoad(self, p):
        self.loaded_workspace = p

    def Exit(self):
        self.exited = True


class FakeBackend:
    def __init__(self, **kw):
        self.app = App(**kw)
        self.tune = self.app

    def cast(self, obj, iface):
        return obj

    def is_activated(self):
        return self.app.activated
