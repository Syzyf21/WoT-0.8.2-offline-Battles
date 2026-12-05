# -*- coding: utf-8 -*-
'''Account commands behind research, vehicle purchase and the money sinks.

The client is Python 2.6: no set/dict comprehensions or set literals here.
'''
from __future__ import absolute_import
import math

import AccountCommands
from debug_utils import LOG_CURRENT_EXCEPTION
from items import ITEM_TYPE_INDICES, vehicles

from gui.mods.offhangar.command_router import RequestResult
from gui.mods.offhangar.data import (
	BERTHS_PRICES,
	FREE_XP_CONVERSION,
	SLOTS_PRICES,
	create_garage_vehicle,
	default_unlocks_for,
	ensure_garage,
	getOfflineShopItems,
	getOfflineShopCacheData,
)
from gui.mods.offhangar.logging import LOG_NOTE
from gui.mods.offhangar.state import get_progress, load_state, save_state

_VEHICLE_FIELDS = ('compDescr', 'crew', 'settings', 'eqs', 'eqsLayout', 'shells', 'shellsLayout')


def _fail(errorStr, resultID=None):
	if resultID is None:
		resultID = AccountCommands.RES_FAILURE
	LOG_NOTE('GarageCommands.fail', errorStr)
	return RequestResult(resultID, errorStr, None)


def _respond(diff):
	from gui.mods.offhangar import command_handlers
	return command_handlers._success_with_update(diff)


def _meta(state):
	meta = state.get('account_meta')
	if not isinstance(meta, dict):
		from gui.mods.offhangar.state import _default_account_meta
		meta = state['account_meta'] = _default_account_meta()
	return meta


def _money_diff(meta):
	return {'credits': int(meta['credits']), 'gold': int(meta['gold'])}


def _array_args(args):
	return args[0] if len(args) == 1 and isinstance(args[0], (list, tuple)) else args


def _loaded_state():
	state = load_state()
	ensure_garage(state)
	return state


def _refresh_header_money():
	'''Push the new balance into the lobby header (the stats diff alone does not repaint it).'''
	import BigWorld

	def _refresh():
		try:
			from gui.WindowsManager import g_windowsManager
			from gui.mods.offhangar.state import get_account_premium_state
			now = get_account_premium_state()
			win = getattr(g_windowsManager, 'window', None)
			if win is None:
				return
			if hasattr(win, 'setGold'):
				win.setGold(now['gold'])
			if hasattr(win, 'setCredits'):
				win.setCredits(now['credits'])
			if hasattr(win, 'setFreeXP'):
				win.setFreeXP(now['freeXP'])
		except Exception:
			pass
	BigWorld.callback(0.05, _refresh)


# --- prices --------------------------------------------------------------------------

def next_slot_price(slots):
	'''Mirror of Shop.getNextSlotPrice for SLOTS_PRICES.'''
	addSlot = slots - SLOTS_PRICES[0]
	if addSlot < 0:
		return 0
	if addSlot < len(SLOTS_PRICES[1]):
		return SLOTS_PRICES[1][addSlot]
	return SLOTS_PRICES[1][-1]


def next_berth_pack_price(berths):
	'''Mirror of Shop.getNextBerthPackPrice for BERTHS_PRICES.'''
	addPack = (berths - BERTHS_PRICES[0]) // BERTHS_PRICES[1]
	if addPack < 0:
		return 0
	if addPack < len(BERTHS_PRICES[2]):
		return BERTHS_PRICES[2][addPack]
	return BERTHS_PRICES[2][-1]


def _shop_price(itemTypeIdx, nationID, key):
	'''(credits, gold) of a shop item, or None when the shop does not sell it.'''
	try:
		price = getOfflineShopItems(for_sync=True)[nationID][itemTypeIdx][0].get(key)
	except Exception:
		return None
	if price is None:
		return None
	return int(price[0]), int(price[1])


def item_price(compactDescr):
	'''(credits, gold) for one unit of a module/shell/device/equipment, None if unknown.'''
	try:
		itemTypeID, nationID, itemID = vehicles.parseIntCompactDescr(compactDescr)
	except Exception:
		return None
	return _shop_price(itemTypeID, nationID, compactDescr)


def charge_item(compactDescr, count, goldForCredits=False):
	'''Pay for `count` units of a shop item from the active profile.

	Returns (ok, statsDiff). Unknown prices are free, so a lookup problem can never
	lock the fitting UI; only a known price that the wallet cannot cover is refused.
	'''
	price = item_price(compactDescr)
	if price is None:
		return True, None
	count = max(1, int(count or 1))
	credits, gold = price[0] * count, price[1] * count
	# Only shells may be bought for credits; gold consumables are gold-only in 0.8.2.
	try:
		if vehicles.parseIntCompactDescr(compactDescr)[0] != ITEM_TYPE_INDICES['shell']:
			goldForCredits = False
	except Exception:
		goldForCredits = False
	if goldForCredits and gold:
		credits, gold = gold * getOfflineShopCacheData()['exchangeRateForShellsAndEqs'], 0
	if not credits and not gold:
		return True, None
	state = load_state()
	meta = _meta(state)
	if meta['credits'] < credits or meta['gold'] < gold:
		return False, None
	meta['credits'] -= credits
	meta['gold'] -= gold
	save_state(state)
	_refresh_header_money()
	return True, {'stats': _money_diff(meta)}


# --- ammunition ----------------------------------------------------------------------

AUTO_LOAD_FLAG = 4      # AccountCommands.VEHICLE_SETTINGS_FLAG.AUTO_LOAD in 0.8.2
DEFAULT_VEHICLE_SETTINGS = 2 | 4    # AUTO_REPAIR | AUTO_LOAD, what data.py gives new vehicles


def shell_unit_price(signedCD):
	'''(credits, gold) of one shell. A negative compactDescr is the client's layout marker
	for "buy this gold shell for credits" (account_shared.LayoutIterator), billed at
	gold x exchangeRateForShellsAndEqs.'''
	price = item_price(abs(int(signedCD)))
	if price is None:
		return 0, 0
	credits, gold = int(price[0]), int(price[1])
	if int(signedCD) < 0 and gold:
		credits, gold = gold * int(getOfflineShopCacheData()['exchangeRateForShellsAndEqs']), 0
	return credits, gold


def pairs_to_dict(seq):
	'''[cd, count, cd, count, ...] -> {abs(cd): count}.'''
	out = {}
	seq = list(seq or ())
	for i in xrange(0, len(seq) - 1, 2):
		cd = abs(int(seq[i]))
		out[cd] = out.get(cd, 0) + max(0, int(seq[i + 1] or 0))
	return out


def plan_shell_fill(layout, loaded, depot, credits, gold, partial=False):
	'''Fill a vehicle up to `layout` the way the server's setAndFillLayouts does: shells
	already in the vehicle first, then the depot, then buy the rest.

	layout  [signedCD, count, ...] (negative CD = gold shell bought for credits)
	loaded  {cd: count} currently in the vehicle
	depot   {cd: count} shells in the depot
	partial False: all or nothing, `short` names the missing currency.
	        True:  buy only what the wallet covers (post-battle auto-resupply).
	Returns a dict:
	  shells  new loaded list [cd, count, ...] in layout order
	  depot   {cd: newCount or None} depot entries that changed (None = now empty)
	  bought  [(cd, (credits, gold), count)] as TechnicalMaintenance reports it
	  cost    (credits, gold) in total
	  short   None, 'SHELLS_NO_CREDITS' or 'SHELLS_NO_GOLD'
	'''
	rest = dict(loaded or {})
	dep = dict(depot or {})
	shells, bought = [], []
	totCr = totGd = 0
	layout = list(layout or ())
	for i in xrange(0, len(layout) - 1, 2):
		scd = int(layout[i])
		cd = abs(scd)
		want = max(0, int(layout[i + 1] or 0))
		have = min(want, rest.get(cd, 0))
		rest[cd] = rest.get(cd, 0) - have
		need = want - have
		fromDepot = min(need, max(0, dep.get(cd, 0)))
		if fromDepot:
			dep[cd] = dep.get(cd, 0) - fromDepot
		need -= fromDepot
		n = 0
		if need > 0:
			uCr, uGd = shell_unit_price(scd)
			n = need
			if partial:
				if uCr:
					n = min(n, max(0, credits - totCr) // uCr)
				if uGd:
					n = min(n, max(0, gold - totGd) // uGd)
			if n > 0:
				totCr += uCr * n
				totGd += uGd * n
				bought.append((cd, (uCr * n, uGd * n), n))
		shells.extend([cd, have + fromDepot + n])
	# Whatever the new layout does not use is unloaded into the depot.
	for cd, left in rest.items():
		if left > 0:
			dep[cd] = dep.get(cd, 0) + left
	changed = {}
	for cd in set(dep.keys()) | set((depot or {}).keys()):
		if int(dep.get(cd, 0)) != int((depot or {}).get(cd, 0)):
			changed[cd] = int(dep[cd]) if dep.get(cd, 0) > 0 else None
	short = None
	if not partial:
		if totCr > credits:
			short = 'SHELLS_NO_CREDITS'
		elif totGd > gold:
			short = 'SHELLS_NO_GOLD'
	return {'shells': shells, 'depot': changed, 'bought': bought, 'cost': (totCr, totGd), 'short': short}


def plan_eqs_fill(target, current, depot, credits, gold, partial=False, slots=None):
	'''Consumables counterpart of plan_shell_fill: three slots of one item each.

	target   [cd x3] wanted layout (0 = empty; a sign is ignored - consumables are
	         always bought at their own price, gold ones in gold)
	current  [cd x3] what the vehicle has now (0 = empty / spent)
	slots    optional set of slot indices to fill; others keep `current` (post-battle
	         auto-equip only refills the slots whose consumable was used up)
	Items already on the vehicle are reused, then the depot, then bought. Items taken
	off go to the depot. Same return dict as plan_shell_fill, with 'eqs' instead of
	'shells' and EQS_NO_CREDITS / EQS_NO_GOLD as `short`.
	'''
	target = [int(x or 0) for x in (list(target or ()) + [0, 0, 0])[:3]]
	current = [abs(int(x or 0)) for x in (list(current or ()) + [0, 0, 0])[:3]]
	dep = dict(depot or {})
	pool = {}
	for i in xrange(3):
		if slots is not None and i not in slots:
			continue
		if current[i]:
			pool[current[i]] = pool.get(current[i], 0) + 1
	out = list(current)
	bought = []
	totCr = totGd = 0
	for i in xrange(3):
		if slots is not None and i not in slots:
			continue
		scd = target[i]
		cd = abs(scd)
		out[i] = 0
		if not cd:
			continue
		if pool.get(cd, 0) > 0:
			pool[cd] -= 1
			out[i] = cd
			continue
		if dep.get(cd, 0) > 0:
			dep[cd] -= 1
			out[i] = cd
			continue
		uCr, uGd = shell_unit_price(cd)   # unsigned: gold consumables are never bought for credits
		if partial and ((uCr and totCr + uCr > credits) or (uGd and totGd + uGd > gold)):
			continue
		totCr += uCr
		totGd += uGd
		bought.append((cd, (uCr, uGd), 1))
		out[i] = cd
	for cd, left in pool.items():
		if left > 0:
			dep[cd] = dep.get(cd, 0) + left
	changed = {}
	for cd in set(dep.keys()) | set((depot or {}).keys()):
		if int(dep.get(cd, 0)) != int((depot or {}).get(cd, 0)):
			changed[cd] = int(dep[cd]) if dep.get(cd, 0) > 0 else None
	short = None
	if not partial:
		if totCr > credits:
			short = 'EQS_NO_CREDITS'
		elif totGd > gold:
			short = 'EQS_NO_GOLD'
	return {'eqs': out, 'depot': changed, 'bought': bought, 'cost': (totCr, totGd), 'short': short}


# --- commands ------------------------------------------------------------------------

def handle_unlock(fake_server, requestID, cmd, args):
	'''CMD_UNLOCK: research item #unlockIdx of the vehicle type with its XP (+ free XP).'''
	try:
		vehTypeCD, unlockIdx = int(args[0]), int(args[1])
		itemTypeID, nationID, typeID = vehicles.parseIntCompactDescr(vehTypeCD)
		if itemTypeID != ITEM_TYPE_INDICES['vehicle']:
			return _fail('WRONG_ARGS', AccountCommands.RES_WRONG_ARGS)
		vehType = vehicles.g_cache.vehicle(nationID, typeID)
		descr = vehType.unlocksDescrs[unlockIdx]
		xpCost, itemCD, required = int(descr[0]), descr[1], descr[2:]

		state = _loaded_state()
		progress = get_progress(state)
		meta = _meta(state)
		unlocks = progress['unlocks']
		if itemCD in unlocks:
			return _fail('ALREADY_UNLOCKED')
		for reqCD in required:
			if reqCD not in unlocks:
				return _fail('REQUIREMENTS_NOT_MET')
		vehXP = int(progress['vehTypeXP'].get(vehTypeCD, 0))
		freeXP = int(meta['freeXP'])
		if vehXP + freeXP < xpCost:
			return _fail('NOT_ENOUGH_XP')

		fromVehicle = min(vehXP, xpCost)
		progress['vehTypeXP'][vehTypeCD] = vehXP - fromVehicle
		meta['freeXP'] = freeXP - (xpCost - fromVehicle)
		unlocks.add(itemCD)
		becameElite = False
		if vehTypeCD not in progress['eliteVehicles']:
			becameElite = True
			for other in vehType.unlocksDescrs:
				if other[1] not in unlocks:
					becameElite = False
					break
			if becameElite:
				progress['eliteVehicles'].add(vehTypeCD)
		save_state(state)

		stats = {
			'unlocks': set([itemCD]),
			'vehTypeXP': {vehTypeCD: progress['vehTypeXP'][vehTypeCD]},
			'freeXP': meta['freeXP'],
		}
		if becameElite:
			stats['eliteVehicles'] = set([vehTypeCD])
		LOG_NOTE('GarageCommands.unlock', vehTypeCD, unlockIdx, itemCD, 'xp', xpCost, 'elite', becameElite)
		_refresh_header_money()
		return _respond({'stats': stats})
	except Exception:
		LOG_CURRENT_EXCEPTION()
		return _fail('OFFLINE_COMMAND_FAILED', AccountCommands.RES_NOT_AVAILABLE)


def handle_buy_vehicle(fake_server, requestID, cmd, args):
	'''CMD_BUY_VEHICLE: [shopRev, vehTypeCompDescr, BUY_VEHICLE_FLAG mask, tankman cost index].'''
	try:
		vehTypeCD, flags = int(args[1]), int(args[2])
		tmanCostIdx = int(args[3]) if len(args) > 3 else 0
		itemTypeID, nationID, typeID = vehicles.parseIntCompactDescr(vehTypeCD)
		row = vehicles.g_list.getList(nationID).get(typeID)
		if itemTypeID != ITEM_TYPE_INDICES['vehicle'] or row is None:
			return _fail('WRONG_ARGS', AccountCommands.RES_WRONG_ARGS)
		if 'secret' in row.get('tags', ()) or row.get('notInShop'):
			return _fail('NOT_IN_SHOP')

		state = _loaded_state()
		progress = get_progress(state)
		meta = _meta(state)
		if vehTypeCD not in progress['unlocks']:
			return _fail('NOT_UNLOCKED')
		if len(state['vehicles']) >= int(meta['slots']):
			return _fail('NO_FREE_SLOT')

		price = _shop_price(ITEM_TYPE_INDICES['vehicle'], nationID, typeID)
		if price is None:
			return _fail('NOT_IN_SHOP')
		credits, gold = price
		buyShells = bool(flags & AccountCommands.BUY_VEHICLE_FLAG.SHELLS)
		recruitCrew = bool(flags & AccountCommands.BUY_VEHICLE_FLAG.CREW)
		crewLevel = None
		if recruitCrew:
			cost = getOfflineShopCacheData()['tankmanCost'][tmanCostIdx]
			credits += int(cost['credits'])
			gold += int(cost['gold'])
			crewLevel = int(cost['roleLevel'])

		vehInvID = create_garage_vehicle(state, nationID, typeID, buyShells, crewLevel)
		record = state['vehicles'][vehInvID]
		if buyShells:
			ammo = record['shells']
			for idx in xrange(0, len(ammo) - 1, 2):
				shellPrice = item_price(ammo[idx])
				if shellPrice is not None:
					credits += shellPrice[0] * int(ammo[idx + 1])
					gold += shellPrice[1] * int(ammo[idx + 1])
		if meta['credits'] < credits or meta['gold'] < gold:
			return _fail('NOT_ENOUGH_MONEY')

		meta['credits'] -= credits
		meta['gold'] -= gold
		newUnlocks = default_unlocks_for(nationID, typeID)
		progress['unlocks'].update(newUnlocks)
		progress['vehTypeXP'].setdefault(vehTypeCD, 0)
		save_state(state)

		vehDiff = {}
		for fieldName in _VEHICLE_FIELDS:
			value = record[fieldName]
			if isinstance(value, list):
				value = list(value)
			elif isinstance(value, dict):
				value = dict(value)
			vehDiff[fieldName] = {vehInvID: value}
		invDiff = {ITEM_TYPE_INDICES['vehicle']: vehDiff}
		if record['crew']:
			tmanBucket = state['items'][ITEM_TYPE_INDICES['tankman']]
			invDiff[ITEM_TYPE_INDICES['tankman']] = {
				'compDescr': dict((tid, tmanBucket['compDescr'][tid]) for tid in record['crew']),
				'vehicle': dict((tid, vehInvID) for tid in record['crew']),
			}
		stats = _money_diff(meta)
		stats['unlocks'] = set(newUnlocks)
		stats['vehTypeXP'] = {vehTypeCD: progress['vehTypeXP'][vehTypeCD]}
		LOG_NOTE('GarageCommands.buyVehicle', vehTypeCD, 'invID', vehInvID, 'credits', credits, 'gold', gold)
		_refresh_header_money()
		return _respond({'inventory': invDiff, 'stats': stats})
	except Exception:
		LOG_CURRENT_EXCEPTION()
		return _fail('OFFLINE_COMMAND_FAILED', AccountCommands.RES_NOT_AVAILABLE)


def handle_free_xp_conv(fake_server, requestID, cmd, args):
	'''CMD_FREE_XP_CONV: [shopRev, xp, vehTypeCompDescr, ...] - turn vehicle XP into free XP for gold.'''
	try:
		arr = [int(v) for v in _array_args(args)]
		xp, vehTypeCDs = arr[1], arr[2:]
		if xp <= 0 or not vehTypeCDs:
			return _fail('WRONG_ARGS', AccountCommands.RES_WRONG_ARGS)
		state = _loaded_state()
		progress = get_progress(state)
		meta = _meta(state)
		xpPerUnit, goldPerUnit = FREE_XP_CONVERSION
		goldCost = int(math.ceil(xp / float(xpPerUnit))) * goldPerUnit
		if meta['gold'] < goldCost:
			return _fail('NOT_ENOUGH_GOLD')
		available = 0
		for cd in vehTypeCDs:
			available += int(progress['vehTypeXP'].get(cd, 0))
		if available < xp:
			return _fail('NOT_ENOUGH_XP')

		vehXPDiff = {}
		remaining = xp
		for cd in vehTypeCDs:
			take = min(remaining, int(progress['vehTypeXP'].get(cd, 0)))
			progress['vehTypeXP'][cd] = int(progress['vehTypeXP'].get(cd, 0)) - take
			vehXPDiff[cd] = progress['vehTypeXP'][cd]
			remaining -= take
		meta['gold'] -= goldCost
		meta['freeXP'] += xp
		save_state(state)
		LOG_NOTE('GarageCommands.freeXPConv', xp, 'gold', goldCost)
		_refresh_header_money()
		return _respond({'stats': {'gold': meta['gold'], 'freeXP': meta['freeXP'], 'vehTypeXP': vehXPDiff}})
	except Exception:
		LOG_CURRENT_EXCEPTION()
		return _fail('OFFLINE_COMMAND_FAILED', AccountCommands.RES_NOT_AVAILABLE)
