# -*- coding: utf-8 -*-
from __future__ import absolute_import
import functools
import time
from itertools import cycle

import items
import nations
from AccountCommands import VEHICLE_SETTINGS_FLAG
try:
	from constants import ACCOUNT_ATTR
except (ImportError, AttributeError):
	import sys
	_c_mod = sys.modules.get('constants')
	if _c_mod is not None and hasattr(_c_mod, 'ACCOUNT_ATTR'):
		ACCOUNT_ATTR = _c_mod.ACCOUNT_ATTR
	else:
		import imp
		try:
			_cm = imp.load_source('wot_common_constants', r'D:\Games\World_of_Tanks\res\scripts\common\constants.pyc')
			ACCOUNT_ATTR = _cm.ACCOUNT_ATTR
		except Exception:
			class ACCOUNT_ATTR(object):
				RANDOM_BATTLES = 1
				SANDBOX = 2
from items import vehicles, ITEM_TYPE_INDICES, _xml
from nations import AVAILABLE_NAMES, INDICES

from gui.mods.offhangar.logging import *
from gui.mods.offhangar.state import (
	DEFAULT_BERTHS, DEFAULT_SLOTS, apply_state_to_inventory, get_progress, is_profile_state_ready, load_state, save_state)
from gui.mods.offhangar.state import daily_xp_factor as _offh_daily_xp_factor
from gui.mods.offhangar.utils import *
from gui.mods.offhangar._constants import *

items.init(True)
vehicles.init(True)
from items.vehicles import g_list, g_cache # noqa: E402

doLog = functools.partial(doLog, 'OFFHANGAR')
LOG_NOTE = functools.partial(doLog, '[NOTE]')
LOG_DEBUG = functools.partial(doLog, '[DEBUG]')

itemTypeNameMap = {
	'guns':    ('vehicleGun', g_cache.guns),
	'turrets': ('vehicleTurret', g_cache.turrets),
	'engines': ('vehicleEngine', g_cache.engines),
	'chassis': ('vehicleChassis', g_cache.chassis),
	'radios':  ('vehicleRadio', g_cache.radios),
	'shells':  ('shell', g_cache.shells)
}

commonItemTypeNameMap = {'optional_devices': ('optionalDevice', g_cache.optionalDevices), 'equipments': ('equipment', g_cache.equipments)}

_OFFLINE_SHOP_ITEMS_CACHE = [None]

def _clone_shop_items(src, for_sync=False):
	# Stock Shop.__onSyncComplete expects 4-tuples (credits, gold, camoFactor, hornFactor)
	# and mutates vehPrices[inNationIdx] in-place into 2-tuples (credits, gold).
	# Direct assignments to Shop._Shop__cache (via getOfflineShopCacheData) bypass
	# __onSyncComplete and therefore MUST receive 2-tuples (credits, gold) so
	# ShopRequester / Vehicle price unpacking never raises ValueError!
	out = {}
	veh_type_idx = ITEM_TYPE_INDICES['vehicle']
	for n_idx, n_map in src.iteritems():
		out[n_idx] = {}
		for t_idx, pair in n_map.iteritems():
			d_copy = dict(pair[0])
			if not for_sync and t_idx == veh_type_idx:
				for k_id, v_tup in list(d_copy.items()):
					if isinstance(v_tup, tuple) and len(v_tup) > 2:
						d_copy[k_id] = (v_tup[0], v_tup[1])
			out[n_idx][t_idx] = (d_copy, set(pair[1]))
	return out

def getOfflineShopItems(for_sync=False):
	if _OFFLINE_SHOP_ITEMS_CACHE[0] is not None:
		return _clone_shop_items(_OFFLINE_SHOP_ITEMS_CACHE[0], for_sync=for_sync)
	shopItems = {nations.NONE_INDEX: {ITEM_TYPE_INDICES['optionalDevice']: ({}, set()), ITEM_TYPE_INDICES['equipment']: ({}, set())}}
	
	for nationIdx in INDICES.values():
		shopItems[nationIdx] = dict((itemType, ({}, set())) for itemType in items.SIMPLE_ITEM_TYPE_INDICES)
		shopItems[nationIdx][ITEM_TYPE_INDICES['vehicle']] = ({}, set())
		
		# Vehicles
		listXmlPath = vehicles._VEHICLE_TYPE_XML_PATH + AVAILABLE_NAMES[nationIdx] + '/list.xml'

		listSection = ResMgr.openSection(listXmlPath)
		turretsIDs_section = ResMgr.openSection(vehicles._VEHICLE_TYPE_XML_PATH + AVAILABLE_NAMES[nationIdx] + '/components/turrets.xml')['ids']
		chassisIDs_section = ResMgr.openSection(vehicles._VEHICLE_TYPE_XML_PATH + AVAILABLE_NAMES[nationIdx] + '/components/chassis.xml')['ids']

		for vname, vsection in listSection.items():
			ctx = (None, listXmlPath + '/' + vname)
			price = _xml.readPrice(ctx, vsection, 'price')

			# Read additional price data
			xmlVehPath = vehicles._VEHICLE_TYPE_XML_PATH + AVAILABLE_NAMES[nationIdx] + '/' + vname + '.xml'
			vehSec = ResMgr.openSection(xmlVehPath)

			# Read turrets and chassis
			for turretName, turretSection in vehSec['turrets0'].items():
				itemData = itemTypeNameMap['turrets']

				turretID = _xml.readInt(ctx, turretsIDs_section, turretName)
				turretPrice = _xml.readPrice(ctx, turretSection, 'price')
				turret = itemData[1](nationIdx)[turretID]

				shopItems[nationIdx][ITEM_TYPE_INDICES[itemData[0]]][0][turret['compactDescr']] = turretPrice

			for chassisName, chassisSection in vehSec['chassis'].items():
				itemData = itemTypeNameMap['chassis']

				chassisID = _xml.readInt(ctx, chassisIDs_section, chassisName)
				chassisPrice = _xml.readPrice(ctx, chassisSection, 'price')
				chassis = itemData[1](nationIdx)[chassisID]

				shopItems[nationIdx][ITEM_TYPE_INDICES[itemData[0]]][0][chassis['compactDescr']] = chassisPrice
			
			priceFactorCamo = vehSec.readFloat('camouflage/priceFactor')
			hornPriceFactor = vehSec.readFloat('horns/priceFactor')
			ResMgr.purge(xmlVehPath, True)

			id = _xml.readInt(ctx, vsection, 'id', 0, 255)

			shopItems[nationIdx][ITEM_TYPE_INDICES['vehicle']][0][id] = (price[0], price[1], priceFactorCamo, hornPriceFactor)
			

		# Modules
		for itemTypeName, itemData in itemTypeNameMap.items():

			xmlPath = vehicles._VEHICLE_TYPE_XML_PATH + AVAILABLE_NAMES[nationIdx] + '/components/' + itemTypeName + '.xml'
			section = ResMgr.openSection(xmlPath)
			moduleIDs_section = section['ids']
			modules_section = section['shared']

			if itemTypeName == 'shells':
				for moduleName, moduleSection in section.items():
					if moduleName != 'icons':
						try:
							ctx = (None, xmlPath + '/' + moduleName)
							id = _xml.readInt(ctx, moduleSection, 'id', 0, 255)
							price = _xml.readPrice(ctx, moduleSection, 'price')
							module = g_cache.shells(nationIdx)[id]

							shopItems[nationIdx][ITEM_TYPE_INDICES['shell']][0][module['compactDescr']] = (price[0], price[1], 0, 0)
							
						except Exception:
							pass
			else:
				for moduleName, moduleSection in modules_section.items():
					ctx = (None, xmlPath + '/' + moduleName)
					id = _xml.readInt(ctx, moduleIDs_section, moduleName)
					price = _xml.readPrice(ctx, moduleSection, 'price')
					module = itemData[1](nationIdx)[id]

					shopItems[nationIdx][ITEM_TYPE_INDICES[itemData[0]]][0][module['compactDescr']] = price
					

		# Common (OptDevices, Equipment)
		for commonItemTypeName, commonItemData in commonItemTypeNameMap.items():

			xmlPath = vehicles._VEHICLE_TYPE_XML_PATH + 'common/' + commonItemTypeName + '.xml'
			section = ResMgr.openSection(xmlPath)

			for oDname, oDsection in section.items():
				ctx = (None, xmlPath + '/' + oDname)
				id = _xml.readInt(ctx, oDsection, 'id')
				price = _xml.readPrice(ctx, oDsection, 'price')
				device = commonItemData[1]()[id]
				
				shopItems[nations.NONE_INDEX][ITEM_TYPE_INDICES[commonItemData[0]]][0][device.compactDescr] = price
				
			
		ResMgr.purge(xmlPath, True)

	_OFFLINE_SHOP_ITEMS_CACHE[0] = shopItems
	return _clone_shop_items(shopItems, for_sync=for_sync)

# (first priced slot, [gold per slot]) and (first priced berth, berths per pack, [gold per pack])
SLOTS_PRICES = (9, [300])
BERTHS_PRICES = (16, 16, [300])
# (vehicle XP, gold) per conversion step
FREE_XP_CONVERSION = (25, 1)

def getOfflineShopCacheData(revision=2, for_sync=False):
	raw_items = getOfflineShopItems(for_sync=True)
	camo_factors = {}
	horn_factors = dict((n_id, {}) for n_id in INDICES.values())
	veh_idx = ITEM_TYPE_INDICES['vehicle']
	for n_id, n_data in raw_items.iteritems():
		if veh_idx in n_data:
			cf_map = {}
			hf_map = horn_factors.setdefault(n_id, {})
			for v_id, p_tup in n_data[veh_idx][0].iteritems():
				if isinstance(p_tup, tuple) and len(p_tup) >= 4:
					cf_map[v_id] = p_tup[2]
					hf_map[v_id] = p_tup[3]
			camo_factors[n_id] = cf_map
	return {
		'rev': revision,
		'prevRev': 0,
		'berthsPrices': BERTHS_PRICES,
		'freeXPConversion': FREE_XP_CONVERSION,
		'dropSkillsCost': {
			0: {'xpReuseFraction': 0.5, 'gold': 0, 'credits': 0},
			1: {'xpReuseFraction': 0.75, 'gold': 0, 'credits': 20000},
			2: {'xpReuseFraction': 1.0, 'gold': 200, 'credits': 0}
		},
		'refSystem': {
			'maxNumberOfReferrals': 50,
			'posByXPinTeam': 10,
			'maxReferralXPPool': 350000,
			'periods': [(24, 3.0), (168, 2.0), (876000, 1.5)]
		},
		'playerEmblemCost': {
			0: (15, True),
			30: (6000, False),
			7: (1500, False)
		},
		'premiumCost': {
			1: 250,
			3: 650,
			7: 1250,
			30: 2500,
			180: 13500,
			360: 24000
		},
		'winXPFactorMode': 0,
		'sellPriceModif': 0.5,
		'passportChangeCost': 50,
		'exchangeRateForShellsAndEqs': 400,
		'exchangeRate': 400,
		'tankmanCost': ({
			'isPremium': False,
			'baseRoleLoss': 0.20000000298023224,
			'gold': 0,
			'credits': 0,
			'classChangeRoleLoss': 0.20000000298023224,
			'roleLevel': 50
		},
		{
			'isPremium': False,
			'baseRoleLoss': 0.10000000149011612,
			'gold': 0,
			'credits': 20000,
			'classChangeRoleLoss': 0.10000000149011612,
			'roleLevel': 75
		},
		{
			'isPremium': True,
			'baseRoleLoss': 0.0,
			'gold': 200,
			'credits': 0,
			'classChangeRoleLoss': 0.0,
			'roleLevel': 100
		}),
		'paidRemovalCost': 10,
		'dailyXPFactor': _offh_daily_xp_factor(),
		'changeRoleCost': 500,
		'items': getOfflineShopItems(for_sync=for_sync),
		'camoPriceFactors': camo_factors,
		'hornPriceFactors': horn_factors,
		'hornCost': (1, 1),
		'camouflageCost': {},
		'customization': dict((nation, {'camouflages': {}}) for nation in INDICES.values()),
		'isEnabledBuyingGoldShellsForCredits': True,
		'slotsPrices': SLOTS_PRICES,
		'freeXPToTManXPRate': 10,
		'sellPriceFactor': 0.5,
		'isEnabledBuyingGoldEqsForCredits': False,
		'playerInscriptionCost': {
			0: (15, True),
			7: (1500, False),
			30: (6000, False),
			'nations': {}
		}
	}

# A new account starts with one tier-1 tank per nation (stock, nothing in the depot).
# Order is the vehInvID order, so keep it stable once profiles exist.
STARTER_VEHICLE_NAMES = ('MS-1', 'Ltraktor', 'T1_Cunningham', 'RenaultFT', 'GB01_Medium_Mark_I')
STARTER_CREW_LEVEL = 50


def _starter_vehicles():
	'''[(nationID, typeID)] of the starter tanks, in STARTER_VEHICLE_NAMES order.'''
	found = {}
	for nationID in nations.INDICES.values():
		for typeID, row in g_list.getList(nationID).items():
			shortName = str(row['name']).split(':')[-1]
			if shortName in STARTER_VEHICLE_NAMES:
				found[shortName] = (nationID, typeID)
	return [found[n] for n in STARTER_VEHICLE_NAMES if n in found]


def default_unlocks_for(nationID, typeID):
	'''Compact descriptors a vehicle brings with it: itself + its stock modules.'''
	unlocked = set([vehicles.makeIntCompactDescrByID('vehicle', nationID, typeID)])
	try:
		unlocked.update(vehicles.g_cache.vehicle(nationID, typeID).autounlockedItems)
	except Exception:
		pass
	try:
		stock = vehicles.VehicleDescr(typeID=(nationID, typeID))
		turret = stock.turrets[0][0]
		for typeName, comp in (('vehicleChassis', stock.chassis), ('vehicleEngine', stock.engine),
			('vehicleFuelTank', stock.fuelTank), ('vehicleRadio', stock.radio),
			('vehicleTurret', turret), ('vehicleGun', turret['guns'][0])):
			unlocked.add(vehicles.makeIntCompactDescrByID(typeName, *comp['id']))
	except Exception:
		pass
	return unlocked


def create_garage_vehicle(state, nationID, typeID, buyShells=True, crewLevel=None):
	'''Add a stock vehicle (optionally with ammo and a freshly recruited crew) to `state`.

	Does not save. Returns the new vehInvID.
	'''
	import items.tankmen
	ids = state.setdefault('next_ids', {})
	vehInvID = int(ids.get('vehicle', 1))
	ids['vehicle'] = vehInvID + 1

	vehicle = vehicles.VehicleDescr(typeID=(nationID, typeID))
	turret = vehicle.turrets[0][0]
	gun = turret['guns'][0]
	turretGun = (vehicles.makeIntCompactDescrByID('vehicleTurret', *turret['id']), vehicles.makeIntCompactDescrByID('vehicleGun', *gun['id']))
	ammo = list(vehicles.getDefaultAmmoForGun(gun)) if buyShells else []

	crew = []
	if crewLevel is not None:
		tmanBucket = state.setdefault('items', {}).setdefault(ITEM_TYPE_INDICES['tankman'], {})
		tmanBucket.setdefault('compDescr', {})
		tmanBucket.setdefault('vehicle', {})
		for tmanCompDescr in items.tankmen.generateTankmen(nationID, typeID, vehicle.type.crewRoles, False, int(crewLevel), []):
			tmanID = int(ids.get('tankman', 1))
			ids['tankman'] = tmanID + 1
			tmanBucket['compDescr'][tmanID] = tmanCompDescr
			tmanBucket['vehicle'][tmanID] = vehInvID
			crew.append(tmanID)

	state.setdefault('vehicles', {})[vehInvID] = {
		'compDescr': vehicle.makeCompactDescr(),
		'crew': crew,
		'settings': VEHICLE_SETTINGS_FLAG.AUTO_REPAIR | VEHICLE_SETTINGS_FLAG.AUTO_LOAD,
		'eqs': [0, 0, 0],
		'eqsLayout': [0, 0, 0],
		'shells': ammo,
		'shellsLayout': {turretGun: list(ammo)} if ammo else {},
	}
	return vehInvID


def ensure_garage(state):
	'''Seed the starter garage and research progress into a brand-new profile state.

	Returns True when `state` was changed (caller must save it).
	'''
	if state.get('garage_ready'):
		return False
	state['vehicles'] = {}
	state['next_ids'] = {'vehicle': 1, 'tankman': 1}
	state.setdefault('items', {})[ITEM_TYPE_INDICES['tankman']] = {'compDescr': {}, 'vehicle': {}}
	progress = get_progress(state)
	for nationID, typeID in _starter_vehicles():
		create_garage_vehicle(state, nationID, typeID, True, STARTER_CREW_LEVEL)
		progress['unlocks'].update(default_unlocks_for(nationID, typeID))
		progress['vehTypeXP'].setdefault(vehicles.makeIntCompactDescrByID('vehicle', nationID, typeID), 0)
	meta = state.get('account_meta')
	if isinstance(meta, dict):
		# States written before the garage was saved carry the old 5-slot / 20-berth defaults.
		meta['slots'] = max(int(meta.get('slots') or 0), DEFAULT_SLOTS)
		meta['berths'] = max(int(meta.get('berths') or 0), DEFAULT_BERTHS)
	state['garage_ready'] = True
	return True


def _load_seeded_state():
	state = load_state()
	# Before login there is no profile file yet; saving would seed the shared fallback
	# state that a new profile later inherits.
	if ensure_garage(state) and is_profile_state_ready():
		save_state(state)
	return state


def getOfflineInventory():

	state = _load_seeded_state()
	data = dict((idx, {}) for idx in ITEM_TYPE_INDICES.values())
	vehData = data[ITEM_TYPE_INDICES['vehicle']] = {
		'repair': {},
		'lastCrew': {},
		'crew': {},
		'settings': {},
		'compDescr': {},
		'eqs': {},
		'eqsLayout': {},
		'shells': {},
		'customizationExpiryTime': {},
		'lock': {},
		'shellsLayout': {}
	}
	data[ITEM_TYPE_INDICES['tankman']] = {
		'vehicle': {},
		'compDescr': {}
	}
	for vehInvID, rec in state['vehicles'].items():
		for fieldName in ('compDescr', 'crew', 'settings', 'eqs', 'eqsLayout', 'shells', 'shellsLayout'):
			if fieldName in rec:
				vehData[fieldName][vehInvID] = rec[fieldName]
	# Tanks still in a battle the player left stay locked (LOCK_REASON.ON_ARENA = 1)
	# until it ends - also across a restart.
	_now_lk = time.time()
	for _pb in (state.get('pending_battles') or ()):
		try:
			if _pb.get('inv_id') in vehData['compDescr'] and float(_pb.get('end_ts', 0)) > _now_lk:
				vehData['lock'][_pb['inv_id']] = 1
		except Exception:
			pass

	# Depot items and crews come from the saved state.
	apply_state_to_inventory(data)
	return {'inventory': data}

def getOfflineStats():
	state = _load_seeded_state()
	attrs = 65534
	prem_exp = 0
	acc_gold = 0
	acc_credits = 0
	acc_freexp = 0
	acc_slots = 9
	acc_berths = 16
	unlocksSet = set()
	eliteSet = set()
	multipliedSet = set()
	vehTypeXP = {}
	try:
		from gui.mods.offhangar.state import get_account_premium_state
		_p_st = get_account_premium_state()
		attrs = int(_p_st['attrs'])
		prem_exp = int(_p_st['premiumExpiryTime'])
		acc_gold = int(_p_st['gold'])
		acc_credits = int(_p_st['credits'])
		acc_freexp = int(_p_st['freeXP'])
		acc_slots = int(_p_st['slots'])
		acc_berths = int(_p_st['berths'])
		unlocksSet = _p_st['unlocks']
		eliteSet = _p_st['eliteVehicles']
		vehTypeXP = _p_st['vehTypeXP']
		multipliedSet = _p_st['multipliedXPVehs']
	except Exception:
		pass

	return {
		'account': {
			'autoBanTime': 0,
			'attrs': attrs,
			'clanDBID': 0,
			'premiumExpiryTime': prem_exp,
			'credits': acc_credits,
			'gold': acc_gold,
			'slots': acc_slots,
			'berths': acc_berths,
			'freeXP': acc_freexp,
			'dossier': '',
			'clanInfo': ('', '', 0, 0, 0),
			'accOnline': 0,
			'accOffline': 0,
			'freeTMenLeft': 0,
			'freeVehiclesLeft': 0,
			'vehicleSellsLeft': 0,
			'captchaTriesLeft': 0,
			'hasFinPassword': True,
			'finPswdAttemptsLeft': 0,
			'tkillIsSuspected': False,
			'denunciationsLeft': 0,
			'tutorialsCompleted': 33553532,
			'battlesTillCaptcha': 99,
			'dailyPlayHours': [0],
			'playLimits': ((0, ''), (0, '')),
		},
		'stats': {
			'credits': acc_credits,
			'gold': acc_gold,
			'freeXP': acc_freexp,
			'attrs': attrs,
			'premiumExpiryTime': prem_exp,
			'vehTypeXP': vehTypeXP,
			'vehTypeLocks': {},
			'restrictions': {},
			'globalVehicleLocks': {},
			'unlocks': unlocksSet,
			'eliteVehicles': eliteSet,
			'multipliedXPVehs': multipliedSet,
			'oldVehInvID': 0,
			'SPA': {'/common/goldfish_bonus_applied/': u'1'},
			'globalRating': 0,
			'fortResource': 0,
			'unitAcceptDeadline': 0,
		},
		'cache': {
			'isFinPswdVerified': True,
		},
		'economics': {
		}
	}

def getOfflineQuestsProgress():
	return {'quests': {}}


import json as _offh_stats_json

_PERSIST_STATS_CACHE = None
_PERSIST_STATS_CACHE_PATH = None

def _get_persist_stats_path():
    '''Battle statistics live next to the active profile's garage state (<nick>_stats.json).'''
    try:
        from gui.mods.offhangar import state as _offh_state
        if _offh_state.is_profile_state_ready():
            root, _ext = os.path.splitext(_offh_state.STATE_FILE)
            if root.endswith('_state'):
                root = root[:-len('_state')]
            return root + '_stats.json'
    except Exception:
        pass
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        user_dir = os.path.join(base_dir, 'offhangar_user')
        if not os.path.isdir(user_dir):
            os.makedirs(user_dir)
        return os.path.join(user_dir, 'account_stats.json')
    except Exception:
        return 'offhangar_account_stats.json'

def _load_persistent_account_stats():
    global _PERSIST_STATS_CACHE, _PERSIST_STATS_CACHE_PATH
    path = _get_persist_stats_path()
    if _PERSIST_STATS_CACHE is not None and _PERSIST_STATS_CACHE_PATH == path:
        return _PERSIST_STATS_CACHE
    _PERSIST_STATS_CACHE_PATH = path
    try:
        if os.path.isfile(path):
            with open(path, 'r') as f:
                data = _offh_stats_json.load(f)
                if isinstance(data, dict):
                    _PERSIST_STATS_CACHE = data
                    return _PERSIST_STATS_CACHE
    except Exception:
        pass
    _PERSIST_STATS_CACHE = {
        'account': {
            'battlesCount': 0, 'wins': 0, 'losses': 0, 'survivedBattles': 0,
            'xp': 0, 'maxXP': 0, 'frags': 0, 'maxFrags': 0,
            'shots': 0, 'hits': 0, 'damageDealt': 0, 'damageReceived': 0,
            'spotted': 0, 'capturePoints': 0, 'droppedCapturePoints': 0,
            'treesCut': 0, 'achievements': {},
        },
        'vehicles': {}
    }
    return _PERSIST_STATS_CACHE

def record_persistent_battle_outcome(veh_cd, is_win, survived, xp, frags=0, shots=0, hits=0, dmg_dealt=0, dmg_recv=0, spotted=0, cap=0, decap=0, medals_list=None, mark_of_mastery=0, is_draw=False, **kwargs):
    global _PERSIST_STATS_CACHE
    if 'damage_dealt' in kwargs and not dmg_dealt:
        dmg_dealt = kwargs['damage_dealt']
    if 'damage_received' in kwargs and not dmg_recv:
        dmg_recv = kwargs['damage_received']
    if 'capture_points' in kwargs and not cap:
        cap = kwargs['capture_points']
    if 'dropped_capture_points' in kwargs and not decap:
        decap = kwargs['dropped_capture_points']
    if 'achievements' in kwargs and medals_list is None:
        medals_list = kwargs['achievements']
    st = _load_persistent_account_stats()
    _now_ts = int(time.time())
    acc = st.setdefault('account', {})
    acc['battlesCount'] = int(acc.get('battlesCount', 0)) + 1
    acc['lastBattleTime'] = _now_ts
    acc['mileage'] = int(acc.get('mileage', 0)) + int(kwargs.get('mileage', 0) or 0)
    acc['battleLifeTime'] = int(acc.get('battleLifeTime', 0)) + int(kwargs.get('life_time', 0) or 0)
    if is_win:
        acc['wins'] = int(acc.get('wins', 0)) + 1
    elif not is_draw:
        acc['losses'] = int(acc.get('losses', 0)) + 1
    if survived:
        acc['survivedBattles'] = int(acc.get('survivedBattles', 0)) + 1
        if is_win:
            acc['winAndSurvived'] = int(acc.get('winAndSurvived', 0)) + 1
    acc['xp'] = int(acc.get('xp', 0)) + int(xp)
    if int(xp) > int(acc.get('maxXP', 0)):
        acc['maxXP'] = int(xp)
        acc['maxXPVehicle'] = int(veh_cd or 0)
    acc['frags'] = int(acc.get('frags', 0)) + int(frags)
    if int(frags) > int(acc.get('maxFrags', 0)):
        acc['maxFrags'] = int(frags)
        acc['maxFragsVehicle'] = int(veh_cd or 0)
    acc['shots'] = int(acc.get('shots', 0)) + int(shots)
    acc['hits'] = int(acc.get('hits', 0)) + int(hits)
    acc['damageDealt'] = int(acc.get('damageDealt', 0)) + int(dmg_dealt)
    acc['damageReceived'] = int(acc.get('damageReceived', 0)) + int(dmg_recv)
    acc['spotted'] = int(acc.get('spotted', 0)) + int(spotted)
    acc['capturePoints'] = int(acc.get('capturePoints', 0)) + int(cap)
    acc['droppedCapturePoints'] = int(acc.get('droppedCapturePoints', 0)) + int(decap)
    ach = acc.setdefault('achievements', {})
    for m_id in (medals_list or []):
        k = str(int(m_id))
        ach[k] = int(ach.get(k, 0)) + 1

    vkey = str(int(veh_cd or 0))
    vehs = st.setdefault('vehicles', {})
    v = vehs.setdefault(vkey, {
        'battlesCount': 0, 'wins': 0, 'losses': 0, 'survivedBattles': 0,
        'xp': 0, 'maxXP': 0, 'frags': 0, 'maxFrags': 0,
        'shots': 0, 'hits': 0, 'damageDealt': 0, 'damageReceived': 0,
        'spotted': 0, 'capturePoints': 0, 'droppedCapturePoints': 0,
        'markOfMastery': 0, 'achievements': {}
    })
    v['battlesCount'] = int(v.get('battlesCount', 0)) + 1
    v['lastBattleTime'] = _now_ts
    v['mileage'] = int(v.get('mileage', 0)) + int(kwargs.get('mileage', 0) or 0)
    v['battleLifeTime'] = int(v.get('battleLifeTime', 0)) + int(kwargs.get('life_time', 0) or 0)
    if is_win:
        v['wins'] = int(v.get('wins', 0)) + 1
    elif not is_draw:
        v['losses'] = int(v.get('losses', 0)) + 1
    if survived:
        v['survivedBattles'] = int(v.get('survivedBattles', 0)) + 1
        if is_win:
            v['winAndSurvived'] = int(v.get('winAndSurvived', 0)) + 1
    v['xp'] = int(v.get('xp', 0)) + int(xp)
    if int(xp) > int(v.get('maxXP', 0)):
        v['maxXP'] = int(xp)
    v['frags'] = int(v.get('frags', 0)) + int(frags)
    if int(frags) > int(v.get('maxFrags', 0)):
        v['maxFrags'] = int(frags)
    v['shots'] = int(v.get('shots', 0)) + int(shots)
    v['hits'] = int(v.get('hits', 0)) + int(hits)
    v['damageDealt'] = int(v.get('damageDealt', 0)) + int(dmg_dealt)
    v['damageReceived'] = int(v.get('damageReceived', 0)) + int(dmg_recv)
    v['spotted'] = int(v.get('spotted', 0)) + int(spotted)
    v['capturePoints'] = int(v.get('capturePoints', 0)) + int(cap)
    v['droppedCapturePoints'] = int(v.get('droppedCapturePoints', 0)) + int(decap)
    if int(mark_of_mastery or 0) > int(v.get('markOfMastery', 0)):
        v['markOfMastery'] = int(mark_of_mastery)
    vach = v.setdefault('achievements', {})
    for m_id in (medals_list or []):
        k = str(int(m_id))
        vach[k] = int(vach.get(k, 0)) + 1

    try:
        with open(_PERSIST_STATS_CACHE_PATH or _get_persist_stats_path(), 'w') as f:
            _offh_stats_json.dump(st, f, indent=2)
    except Exception:
        pass
    return st


# --- Service record ------------------------------------------------------------------
# 0.8.2's dossier (res/scripts/common/dossiers) is FLAT: records are addressed by name -
# d['xp'], d['battlesCount'], d['medalKay'], d['vehDossiersCut'] - from RECORD_NAMES.
# The old fillers wrote d['total'] / d['a15x15'] / d['max15x15'], a layout from much later
# clients; every one of those raised KeyError inside a bare except, so the service record
# stayed empty.

from debug_utils import LOG_CURRENT_EXCEPTION

_DOSSIER_STAT_RECORDS = (
    'xp', 'battlesCount', 'wins', 'losses', 'survivedBattles', 'winAndSurvived',
    'frags', 'shots', 'hits', 'spotted', 'damageDealt', 'damageReceived',
    'capturePoints', 'droppedCapturePoints', 'battleLifeTime', 'treesCut',
    'lastBattleTime', 'maxXP', 'maxFrags',
)
# Battle Hero records; battleHeroes is their total.
_BATTLE_HERO_RECORDS = ('warrior', 'invader', 'sniper', 'defender', 'steelwall', 'supporter', 'scout', 'evileye')


def _dossier_set(d, name, value):
    try:
        if d.hasRecord(name):
            d[name] = value
            return True
    except Exception:
        pass
    return False


def _fill_dossier_common(d, info):
    for name in _DOSSIER_STAT_RECORDS:
        if name in info:
            _dossier_set(d, name, int(info.get(name, 0) or 0))
    # Medals are stored by RECORD_NAMES index (the same ids the battle results use).
    heroes = 0
    try:
        from dossiers import RECORD_NAMES
        for k, count in (info.get('achievements') or {}).items():
            try:
                name = RECORD_NAMES[int(k)]
            except Exception:
                continue
            if name == 'markOfMastery':
                continue
            if _dossier_set(d, name, int(count or 0)) and name in _BATTLE_HERO_RECORDS:
                heroes += int(count or 0)
    except Exception:
        pass
    if heroes:
        _dossier_set(d, 'battleHeroes', heroes)


def populate_account_dossier_descr(d):
    """Fill an empty 0.8.2 account dossier (the service record) from the profile's stats."""
    try:
        st = _load_persistent_account_stats()
        acc = st.get('account', {})
        if int(acc.get('battlesCount', 0) or 0) <= 0:
            return d
        _fill_dossier_common(d, acc)
        for name in ('maxXPVehicle', 'maxFragsVehicle'):
            if acc.get(name):
                _dossier_set(d, name, int(acc[name]))
        cut = {}
        for vk, vinfo in (st.get('vehicles') or {}).items():
            try:
                vcd, vb = int(vk), int(vinfo.get('battlesCount', 0) or 0)
            except Exception:
                continue
            if vcd > 0 and vb > 0:
                # dossiers.utils.unpackVehDossiersCut: (battlesCount, wins, markOfMastery)
                cut[vcd] = (vb, int(vinfo.get('wins', 0) or 0), int(vinfo.get('markOfMastery', 0) or 0))
        if cut:
            _dossier_set(d, 'vehDossiersCut', cut)
    except Exception:
        LOG_CURRENT_EXCEPTION()
    return d


def populate_vehicle_dossier_descr(d, veh_cd=None):
    """Fill an empty 0.8.2 vehicle dossier (a tank's page in the service record)."""
    try:
        st = _load_persistent_account_stats()
        vinfo = (st.get('vehicles') or {}).get(str(int(veh_cd or 0))) if veh_cd else None
        if not vinfo or int(vinfo.get('battlesCount', 0) or 0) <= 0:
            return d
        _fill_dossier_common(d, vinfo)
        if int(vinfo.get('markOfMastery', 0) or 0) > 0:
            _dossier_set(d, 'markOfMastery', int(vinfo['markOfMastery']))
    except Exception:
        LOG_CURRENT_EXCEPTION()
    return d
