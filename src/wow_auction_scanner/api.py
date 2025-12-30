import requests 
from datetime import datetime, timedelta
from typing import Literal
from pathlib import Path
from dataclasses import dataclass
from time import sleep
import json
import logging
import os
import diskcache

Region = Literal["us", "eu", "kr", "tw", "cn"]
NamespaceType = Literal["static", "dynamic", "profile"]

CACHE_EXPIRY_ONE_HOUR = 60.0 * 60.0
CACHE_EXPIRY_ONE_DAY = CACHE_EXPIRY_ONE_HOUR * 24.0

@dataclass
class AccessToken:
    token: str 
    token_type: str 
    expiry: datetime 
    extra: dict 

class BnetApi:

    client_credentials_token: AccessToken
    request_cache: diskcache.Cache 

    def __init__(self, client_id: str, client_secret: str):
        cache_dir = Path(".cache")
        if not cache_dir.exists():
            cache_dir.mkdir()
        self.cache = diskcache.Cache(".cache")
        self.client_credentials_token = self._obtain_client_credential_flow_token(client_id, client_secret)

    def get_connected_realms(self, region: Region, force_refresh: bool = False) -> list[dict]:
        """
        Get a list of all connected realm infos.
        Endpoint /data/wow/connected-realm/index
        """

        # Check cache
        if not force_refresh:
            if (cached := self.cache.get(f"realm-list,{region}")) is not None:
                logging.info("Using cached realm list.")
                return cached

        # Not cached, get new one
        base_url = self._base_url_for_region(region)
        token = self._get_valid_client_token().token
        index_response = requests.get(
            url=f"{base_url}/data/wow/connected-realm/index",
            params={
                "namespace": f"dynamic-{region}",
            },
            headers={
                "Authorization": f"Bearer {token}",
            }
        )
        if not index_response.ok:
            raise RuntimeError(f"Failed to fetch realms.\n{index_response.text}")
        jsn = index_response.json()
        result = []
        for realm_link in jsn["connected_realms"]:
            url = realm_link["href"]
            realm_response = requests.get(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                }
            )
            if not realm_response.ok:
                raise RuntimeError(f"Failed to fetch realm '{url}'.\n{realm_response.text}")
            result.append(realm_response.json())
        self.cache.set(f"realm-list,{region}", result, expire=CACHE_EXPIRY_ONE_DAY)
        return result

    def get_auctions(self, region: Region, connected_realm_id: int, force_refresh: bool = False) -> dict:
        """ 
        Get all non-commodity auctions for a connected realm.
        Endpoint /data/wow/connected-realm/{connected_realm_id}/auctions
        This data only updates once per hour (subject to change) so don't use this for sniping.
        """

        if not force_refresh:
            if (cached := self.cache.get(f"auctions,{region},{connected_realm_id}")) is not None:
                logging.info(f"Using cached auctions for realm {region}-{connected_realm_id}.")
                return cached

        base_url = self._base_url_for_region(region)
        token= self._get_valid_client_token().token 
        response = requests.get(
            url=f"{base_url}/data/wow/connected-realm/{connected_realm_id}/auctions",
            params={
                "namespace": f"dynamic-{region}",
            },
            headers={
                "Authorization": f"Bearer {token}",
            }
        )
        # Handle rate limiting.
        if response.status_code == 429:
            logging.warning("Hit API rate limit. Waiting and retrying...")
            sleep(30.0)
            return self.get_auctions(region, connected_realm_id, force_refresh)

        if not response.ok:
            raise RuntimeError(f"Failed to fetch auctions for realm {region}-{connected_realm_id}.\n{response.text}")

        result = response.json()
        self.cache.set(key=f"auctions,{region},{connected_realm_id}", value=result, expire=CACHE_EXPIRY_ONE_HOUR)
        return result

    def get_item_search(self, region: Region, name: str, force_refresh: bool = False) -> list[dict]:
        """ 
        Search for an item by its name in en_US locale.
        Handles pagination and just returns a list of all search results.
        Endpoint /data/wow/search/item
        """

        # Check cache
        if not force_refresh:
            if (cached := self.cache.get(f"item-search,{region},{name}")) is not None:
                logging.info("Using cached item search result.")
                return cached
        
        # Start new search
        base_url = self._base_url_for_region(region)
        token= self._get_valid_client_token().token 

        result = []

        page = 1
        while True:
            response = requests.get(
                url=f"{base_url}/data/wow/search/item",
                params={
                    "namespace": f"static-{region}",
                    "name.en_US": name,
                    "_page": page,
                },
                headers={
                    "Authorization": f"Bearer {token}",
                }
            )
            if not response.ok:
                raise RuntimeError(f"Failed to search item.\n{response.text}")

            page_result = response.json()
            result.extend(page_result["results"])
            # Handle pagination
            if page_result["page"] < page_result["pageCount"]:
                page += 1
            else:
                break
        self.cache.set(key=f"item-search,{region},{name}", value=result, expire=CACHE_EXPIRY_ONE_DAY)
        return result

    def get_item(self, region: Region, id: int, force_refresh: bool = False) -> dict:
        """ 
        Get info about a specific item.
        Enpoint /data/wow/item/{id}
        """

        if not force_refresh:
            if (cached := self.cache.get(f"get-item,{region},{id}")) is not None:
                logging.info(f"Using cached item info for {id}.")
                return cached

        base_url = self._base_url_for_region(region)
        token= self._get_valid_client_token().token 
        response = requests.get(
            url=f"{base_url}/data/wow/item/{id}",
            params={
                "namespace": f"static-{region}",
            },
            headers={
                "Authorization": f"Bearer {token}",
            }
        )
        # Handle rate limiting.
        if response.status_code == 429:
            logging.warning("Hit API rate limit. Waiting and retrying...")
            sleep(30.0)
            return self.get_item(region, id, force_refresh)

        if not response.ok:
            raise RuntimeError(f"Failed to fetch item data for {id}.\n{response.text}")

        result = response.json()
        self.cache.set(key=f"get-item,{region},{id}", value=result, expire=CACHE_EXPIRY_ONE_DAY)
        return result

    def _base_url_for_region(self, region: Region) -> str:
        match region:
            case "us" | "eu" | "kr" | "tw":
                return f"https://{region}.api.blizzard.com"
            case "cn":
                return "https://gateway.battlenet.com.cn"
            case x:
                raise ValueError(f"Invalid region: {x}")

    def _get_valid_client_token(self) -> AccessToken:
        """Get a client credentials flow token that is valid. Refreshes the current token if necessary."""
        if self.client_credentials_token.expiry >= datetime.now() + timedelta(seconds=5):
            return self.client_credentials_token
        logging.info("Refreshing client token.")
        self.client_credentials_token = self._obtain_client_credential_flow_token(
            client_id=os.getenv["BNET_API_CLIENT_ID"],
            client_secret=os.getenv["BNET_API_CLIENT_SECRET"],
        )
        return self.client_credentials_token

    def _obtain_client_credential_flow_token(self, client_id: str, client_secret: str) -> AccessToken:
        """
        Obtain a client credentials flow token.
        See: https://community.developer.battle.net/documentation/guides/using-oauth/client-credentials-flow
        This method caches previous tokens and reuses them if they are still valid.
        """

        # Try to get a cached token to avoid making a new request.
        cached_token: AccessToken = self.cache.get("client-token")
        if cached_token:
            logging.info("Using cached client token.")
            return cached_token
        
        # Get a new token from blizzard
        client_credenticals_response = requests.post(
            url="https://oauth.battle.net/token",
            auth=(client_id, client_secret),
            data={
                "grant_type": "client_credentials",
            }
        )
        if not client_credenticals_response.ok:
            raise RuntimeError(f"Failed to authenticate using client credentials flow.\n{client_credenticals_response.text}")
        response = client_credenticals_response.json()
        token = AccessToken(
            token=response["access_token"],
            token_type=response["token_type"],
            expiry=datetime.now() + timedelta(seconds=response["expires_in"]),
            extra=response,
        )
        logging.info("Got a fresh token from Blizzard.")
        self.cache.set("client-token", token, expire=(token.expiry - datetime.now()).total_seconds() - 300.0)
        return token