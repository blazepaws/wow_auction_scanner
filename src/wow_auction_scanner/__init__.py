from dotenv import load_dotenv
from .api import BnetApi, Region
import os
import json
import logging
import argparse
from typing import get_args
from tabulate import tabulate
from difflib import SequenceMatcher

def format_gold_value(value: int) -> str:
    """Prices are given as an integer and need to be converted into gold silver and copper to be useful."""
    str_value = str(value)
    copper = str_value[-2:]
    silver = str_value[-4:-2]
    gold = str_value[:-4]
    result = []
    if not gold and not silver and not copper:
        return "0g"
    if gold:
        result.append(gold + "g")
    if silver:
        result.append(silver + "s")
    if copper:
        result.append(copper + "c")
    return " ".join(result)

def find_auctions_for_item(auction_data: dict, item_id: int) -> list[dict]:
    res = []
    for auction in auctions["auctions"]:
        if auction["item"]["id"] == item_id:
            res.append(auction)

def get_local_realm_name(realm_data: dict) -> str:
    """
    Returns the name of the realm in the local language.
    This is useful, because when you choose the realm to make your character the game shows it in its native language.
    """
    locale = realm_data["locale"]
    # The underscore is sometimes missing in the locale string.
    if "_" not in locale:
        locale = locale[:2] + "_" + locale[2:]

    # Try to get the exact locale first
    if locale in realm_data["name"]:
        return realm_data["name"][locale]
    
    # Fall back to language only, not dialect 
    language = locale.split("_")[0]
    for key in realm_data["name"].keys():
        if key.startswith(language):
            return realm_data["name"][key]
        
    # Fall back to en_US
    return realm_data["name"]["en_US"]

def compile_auction_results(api: BnetApi, region: Region, item_id: int, item_name: str, connected_realms: list[dict]) -> list[dict]:

    result = []
    for connected_realm in connected_realms:
        realm_names = [get_local_realm_name(realm) for realm in connected_realm["realms"]]
        logging.info(f"Loading auction data for connected realm {realm_names}.")
        id = connected_realm["id"]
        all_auctions = api.get_auctions(region=region, connected_realm_id=id)

        # List of all auctions for this item ID. 
        # May include multiple ilvls or pet levels etc.
        auctions = list(filter(lambda x: x["item"]["id"] == item_id, all_auctions["auctions"]))

        # Skip this connected realm. No auctions listed.
        if len(auctions) == 0:
            continue

        # Find the cheapest entry for bid and buyout.
        # Note that not every auction has a bid value.
        cheapest_by_buyout = sorted(auctions, key=lambda x: x.get("buyout", 1e20))[0]
        cheapest_by_bid = sorted(auctions, key=lambda x: x.get("bid", 1e20))[0]

        # Combine that price data into a row for our result table.
        # We duplicate the entry for each realm in the connected realm.
        # Connected realms are not something the user should have to know.
        bid = cheapest_by_bid.get("bid")
        buyout = cheapest_by_buyout["buyout"]
        bid_str = format_gold_value(bid) if bid else None 
        buyout_str = format_gold_value(buyout) if buyout else None
        for realm in realm_names:
            result.append({
                "Realm": realm,
                "Buyout": buyout_str,
                "Bid": bid_str,
                "Language": connected_realm["realms"][0]["category"]["en_US"],
                "_bid": bid,
                "_buyout": buyout,
            })

    return result

def find_item(api: BnetApi, region: Region, item: str) -> tuple[int, str]:

    # User provided item ID. Fetch info.
    if item.isnumeric():
        item_info = api.get_item(region, int(item))
        return item_info["id"], item_info["name"]["en_US"]

    # User provided item name. Fetch search results and process them.
    else:
        item_search = api.get_item_search(region=region, name=item)
        # Only include exact name matches
        exact_matches = list(filter(lambda x: x["data"]["name"]["en_US"] == item, item_search))
        # Summarize the search results in a way users can read.
        possible_matches = [name["data"]["name"]["en_US"] + " (" + str(name["data"]["id"]) + ")" for name in item_search]

        # No results found
        if len(exact_matches) == 0:
            print("No item found matching this name.")
            if possible_matches:
                sorted_matches = sorted(possible_matches, key=lambda x: SequenceMatcher(None, item, x).ratio(), reverse=True)
                print(f"Did you mean any of these?\n")
                for match in sorted_matches[:20]:
                    print(match)
            exit(0)

        # Multiple items share the same name, the user has to provide an item ID in this case.
        set_of_ids = set()
        for item in exact_matches:
            set_of_ids.add(item["data"]["id"])
        if len(set_of_ids) != 1:
            print("There are multiple items that share this name. Please provide an item ID.")
            if possible_matches:
                print(f"Found items:\n{possible_matches}")
            exit(0)
        
        return exact_matches[0]["data"]["id"], exact_matches[0]["data"]["name"]["en_US"]

def postprocess_table(auctions: list[dict]) -> list[dict]:

    # Make sure the cheapest auctions show up at the top.
    def sorting_function(x) -> int:
        if x["_bid"] is None:
            return x["_buyout"]
        if x["_buyout"] < x["_bid"]:
            return x["_buyout"]
        return x["_bid"]
    sorted_auctions = sorted(auctions, key=sorting_function)

    # Remove metadata
    for entry in sorted_auctions:
        del entry["_bid"]
        del entry["_buyout"]

    return sorted_auctions

def main() -> None:

    # Load the .env file's variables into the process' environment.
    load_dotenv()

    # Define command line arguments
    arg_parser = argparse.ArgumentParser(
        prog="wow-auction-scanner",
        description="Searches for an item across all auction houses of a region and lists the current lowest bid."
    )
    arg_parser.add_argument("region", choices=get_args(Region))
    arg_parser.add_argument("item")
    args = arg_parser.parse_args()

    region = args.region 
    item = args.item

    # Authenticate with the bnet API
    bnet = BnetApi(
        client_id=os.environ["BNET_API_CLIENT_ID"], 
        client_secret=os.environ["BNET_API_CLIENT_SECRET"],
    )

    # Find the item
    item_id, item_name = find_item(bnet, region, item)

    # Scan all auction houses and compile a table of their cheapest listings
    connected_realms = bnet.get_connected_realms(region=region)
    auctions = compile_auction_results(
        api=bnet, 
        region=region, 
        item_id=item_id, 
        item_name=item_name, 
        connected_realms=connected_realms,
    )
    auctions = postprocess_table(auctions)

    # Present the final price table to the user.
    print(f"Prices for '{item_name}' ({item_id})")
    print("Please note that the data only updates roughly every hour.\n")
    print(tabulate(auctions, headers="keys"))
