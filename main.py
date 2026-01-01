from skyfield.api import EarthSatellite, wgs84, load
import os
import time
import argparse
import tqdm
import requests
from datetime import datetime, timedelta, timezone
import numpy as np
import colorama

EARTH_RADIUS = 6371

TLE_FILE = "celestrak.tle"
REFRESH_INTERVAL = 6 * 3600 # 3600 seconds = 1 hour

colorama.init()
ts = load.timescale()

print(datetime.now(), f"Loading ephemeris.")
eph = load('de421.bsp') # Ephemeris
sun = eph['sun']

parser = argparse.ArgumentParser(description="Predicts satellites that might be visible from the ISS's earth-facing camera")
parser.add_argument("-i", "--interval", type=int, default=3, help="number of hours to look forward (or backwards!)")
parser.add_argument("-b", "--back", action="store_true", help="Search in the past rather than predict future passes")
parser.add_argument("-u", "--utc", action="store_true", help="Displays time in UTC rather than local time")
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

def distanceBetween(aPos, bPos):

	return np.linalg.norm(aPos.position.km - bPos.position.km)

################################################################################

def reportSatellite(satISS, sat, dt):

	t = ts.from_datetime(dt)

	ISSPos = satISS.at(t)
	ISSPt = ISSPos.subpoint()
	ISSAlt = ISSPt.elevation.km

	satPos = sat.at(t)
	satPt = satPos.subpoint()
	satAlt = satPt.elevation.km

	# In what direction is it?
	lookVec = satPos.position.km - ISSPos.position.km

	# What is the satellite's relative velocity?
	relativeVelocity = np.linalg.norm(satPos.velocity.km_per_s - ISSPos.velocity.km_per_s)

	# What's the angle between this vector and "down"?
	lookAngle = angleBetween(-ISSPos.position.km, lookVec)

	if (args.utc):
		displayTime = dt
	else:
		displayTime = dt.astimezone()

	#groundObserver = wgs84.latlon(satPt.latitude.degrees, satPt.longitude.degrees)
	#astrometric = groundObserver.observe(sun).at(t)
	#sunAlt, sunAz, _ = astrometric.apparent().altaz()
	isLit = satPos.is_sunlit(eph)

	text = f"{sat.name:<23} {displayTime.isoformat()} angle: {lookAngle:6.2f} rel.v: {relativeVelocity:5.2f} km/s sunlit: {str(isLit):<5} height: {satAlt:7.2f} (ISS = {ISSAlt:7.2f})"

	# Field of view of earh-facing camera is approx 34 degrees wide.
	if (lookAngle < 20) and (isLit):
		print(colorama.Fore.GREEN + text + colorama.Style.RESET_ALL)
	elif (lookAngle < 20) or (isLit):
		print(colorama.Fore.YELLOW + text + colorama.Style.RESET_ALL)
	else:
		print(text)
	
################################################################################

def minHeight(sat, start, end, interval):

	heights = []

	dt = start
	while dt < end:
		t = ts.from_datetime(dt)
		satPos = sat.at(t)
		subPt = satPos.subpoint()
		heights.append(subPt.elevation.km)
		dt += interval

	return min(heights)

################################################################################

def	getClosestPass(aSat, bSat, dt):

	# Thanks ChatGPT for doing it all for me! ;)
	t = ts.from_datetime(dt)

	aPos = aSat.at(t)
	bPos = bSat.at(t)

	deltaR = np.array(bPos.position.km) - np.array(aPos.position.km)
	deltaV = np.array(bPos.velocity.km_per_s) - np.array(aPos.velocity.km_per_s)

	deltaVNorm2 = np.dot(deltaV, deltaV)
	if (deltaVNorm2 == 0.0):
		tClosest = 0
	else:
		tClosest = -np.dot(deltaR, deltaV) / deltaVNorm2

	# return the number of seconds offset
	return tClosest

################################################################################

def preFilter(sats, height=500):

	print(datetime.now(), f"Filtering out satellites above {height} km. Starting with {len(sats)} satellites.")

	# Remove any satellites that don't go below the "height" in
	# a 24 hour period
	retSats = {}

	start = datetime.now(timezone.utc)
	end = start + timedelta(hours=24)
	checkInterval = timedelta(hours=4)

	# Loop through the satellites and make a few checks at different times
	for name in sats:
		s = sats[name]
		x = minHeight(s, start, end, checkInterval)

		if x < height:
			# Add it to the monitoring list
			retSats[name] = s

	print(datetime.now(), f"Filtering complete. {len(retSats)} satellites remain.")
	return retSats

################################################################################

def angleBetween(u, v): # two vectors

	# Dot product and norms
	cos_theta = np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v))

	# Clip to handle numerical errors
	cos_theta = np.clip(cos_theta, -1.0, 1.0)

	# Angle in radians
	theta_rad = np.arccos(cos_theta)

	# Convert to degrees
	theta_deg = np.degrees(theta_rad)

	return theta_deg

################################################################################

def duplicatePass(passes, newSat, newTime):

	# Check the array to see if we've already got a similar pass
	for sat, bestTime in passes:
		if (newSat.name == sat.name):
			# Check the time delta
			difference = bestTime - newTime
			if abs(difference.total_seconds()) < 5:
				return True

	return False

################################################################################

if (TLENeedsRefresh()):
	print(datetime.now(), f"Refreshing TLE file.")
	downloadTLE()

# Open the file, and see if there's a way to shortcut doing a lot
# of calculations - maybe ignore satellites higher than the ISS?
satellites = loadSatellites()
satellites = preFilter(satellites)

# plot the position of the ISS every X seconds for the next Y hours
satISS = satellites["ISS (ZARYA)"]

if (args.back):
	end = datetime.now(timezone.utc)
	start = end - timedelta(hours=args.interval)
else:
	start = datetime.now(timezone.utc)
	end = start + timedelta(hours=args.interval)

delta = timedelta(seconds=10)

print()

# Collect a list of "passes"
passes = []

# Start a progress bar
totalSeconds = (end - start).total_seconds()
pbar = tqdm.tqdm(total=totalSeconds, unit="s", unit_scale=True)

dt = start
while (dt < end):

	t = ts.from_datetime(dt)

	# Now check all the satellites and plot their distance from the ISS
	ISSPos = satISS.at(t)
	ISSPt = ISSPos.subpoint()
	ISSAlt = ISSPt.elevation.km

	for name in satellites:

		sat = satellites[name]
		satPos = sat.at(t)

		distance = distanceBetween(ISSPos, satPos)

		# Is it DOCKED at the ISS or *IS* the ISS itself?
		if (distance < 0.1): continue

		# Is it unlikely to get close enough to be seen?
		if (distance > 100): continue

		# Is it BELOW the ISS so the camera can see it?
		satPt = satPos.subpoint()
		satAlt = satPt.elevation.km
		if satAlt > ISSAlt: continue

		# If we've gotten this far, then this satellite is worth a closer look!
		bestTime = dt
		bestDelta = getClosestPass(satISS, sat, bestTime)
		while abs(bestDelta) > 0.1: # If we are more than X seconds off, then get a better time
			bestTime += timedelta(seconds=bestDelta)
			bestDelta = getClosestPass(satISS, sat, bestTime)

		if not duplicatePass(passes, sat, bestTime):
			passes.append((sat, bestTime))
		
	dt += delta
	pbar.update(delta.total_seconds())

# Close the progress bar so we can print normally
pbar.close()

for sat, bestTime in passes:
	reportSatellite(satISS, sat, bestTime)

print()
print(datetime.now(), f"Done!")

