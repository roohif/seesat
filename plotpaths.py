import simplekml
import pyproj
import requests
import argparse
from skyfield.api import EarthSatellite, wgs84, load
from datetime import datetime, timedelta, timezone
import time
import os

TLE_FILE = "celestrak.tle"
REFRESH_INTERVAL = 6 * 3600 # 3600 seconds = 1 hour

geod = pyproj.Geod(ellps="WGS84")

ts = load.timescale()

parser = argparse.ArgumentParser()
parser.add_argument("satellite", help="The name of the satellite you want to plot the path of (in addition to the ISS)")
parser.add_argument("datetime", help="The datetime (in ISO format) of the closest pass")
args = parser.parse_args()

################################################################################

def TLENeedsRefresh():

    if not os.path.exists(TLE_FILE):
        return True
    age_seconds = time.time() - os.path.getmtime(TLE_FILE)
    return age_seconds > REFRESH_INTERVAL

################################################################################

def downloadTLE():

	print(datetime.now(), f"Downloading TLE file from celestrak.org")
	URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=active&FORMAT=tle"

	r = requests.get(URL)
	r.raise_for_status()  # fail fast if download failed

	with open(TLE_FILE, "wb") as f:
		f.write(r.content)

	return

################################################################################

def loadSatellites():

	print(datetime.now(), f"Loading satellites from \"{TLE_FILE}\"")
	retDict = {}

	with open(TLE_FILE) as f:
		lines = [line.strip() for line in f if line.strip()]  # skip blank lines

	for i in range(0, len(lines), 3):

		name = lines[i]
		line1 = lines[i+1]
		line2 = lines[i+2]

		retDict[name] = EarthSatellite(line1, line2, name)

	return retDict

################################################################################

def plotGxTrack(kml, name, coords):

	track = kml.newgxtrack(name=name)
	track.altitudemode = simplekml.AltitudeMode.absolute

	whens = [timestamp.strftime("%Y-%m-%dT%H:%M:%SZ") for lon, lat, alt, timestamp in coords]
	points = [(lon, lat, alt) for lon, lat, alt, timestamp in coords]

	track.newwhen(whens)
	track.newgxcoord(points)

################################################################################

if (TLENeedsRefresh()):
	print(datetime.now(), f"Refreshing TLE file.")
	downloadTLE()

# Open the file, and see if there's a way to shortcut doing a lot
# of calculations - maybe ignore satellites higher than the ISS?
satellites = loadSatellites()

print(f"{len(satellites)} satellites loaded.")

ISS = satellites["ISS (ZARYA)"]
sat = satellites[args.satellite]

argDate = datetime.fromisoformat(args.datetime)
start = argDate - timedelta(seconds=30)
end = argDate + timedelta(seconds=30)

coordsISS = []
coordsSat = []

dt = start
while dt < end:
	t = ts.from_datetime(dt)

	posISS = ISS.at(t)
	ptISS = posISS.subpoint()
	coordsISS.append((ptISS.longitude.degrees, ptISS.latitude.degrees, ptISS.elevation.m, dt))

	posSat = sat.at(t)
	ptSat = posSat.subpoint()
	coordsSat.append((ptSat.longitude.degrees, ptSat.latitude.degrees, ptSat.elevation.m, dt))

	dt += timedelta(seconds=1)

kml = simplekml.Kml()

# ISS Path and tour
# plotLinestring(kml, coordsISS)
plotGxTrack(kml, "ISS", coordsISS)

# Satellite path and gxtrack
# plotLinestring(kml, coordsSat)
plotGxTrack(kml, args.satellite, coordsSat)

# Save file
kml.save("path.kml")