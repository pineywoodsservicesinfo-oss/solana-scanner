# ============================================
# AUTO WALLET ADDER
# ============================================

import asyncio
from reputation import whitelist_wallet, blacklist_wallet

# ============================================
# ADD YOUR WALLETS HERE
# ============================================

WALLETS_TO_WHITELIST = [
    ("6KPYDyuRnpuKcm1TerUmwLd2BcaihvhF4Ccrr8beruu2", "ELITE - 4 confirmed wins"),
    ("Bgokg3jutarxEMWQVospwUucSQfpG6Jw27jRbMxcvU2q", "HIGH - 3 wins"),
    ("CatyeC3LgBxub7HcpW2n7cZZZ66CUKdcZ8DzHucHrSiP", "HIGH - 3 wins"),
    ("avg1twbiWyaGiaw8o7gF9uYho5CvBRSwt6xJZuEZuME",  "MODERATE - 2 wins"),
    ("4r33xEKAD2cNMrC9NyJy8nb4XmruUKebZ6LZZm65PVUZ", "MODERATE - 2 wins"),
    ("8L2y55D11k63CAftvW7uMM2mBhtMxLoLnivG9uY2bt8j", "MODERATE - 2 wins"),
    ("54Pz1e35z9uoFdnxtzjp7xZQoFiofqhdayQWBMN7dsuy", "MODERATE - 2 wins"),
    ("gasTzr94Pmp4Gf8vknQnqxeYxdgwFjbgdJa4msYRpnB",  "MODERATE - 2 wins"),
    ("FdeQrR8Xwm9ieSnvehHGPXkcVKuA9LwtLqQ6Yp7mDvFc", "MODERATE - 2 wins"),
]

WALLETS_TO_BLACKLIST = [
    # Add known bad wallets here
    # ("wallet_address", "rug", "reason"),
]


# ============================================
# AUTO ADD ALL WALLETS
# ============================================

async def add_all_wallets():
    print("========================================")
    print("AUTO WALLET ADDER")
    print("========================================")

    # Whitelist
    print("\nWhitelisting " + str(len(WALLETS_TO_WHITELIST)) + " wallets...")
    for address, notes in WALLETS_TO_WHITELIST:
        try:
            await whitelist_wallet(address, notes)
            print("Whitelisted: " + address[:8] + "... | " + notes)
        except Exception as e:
            print("Error whitelisting " + address[:8] + ": " + str(e))

    # Blacklist
    if WALLETS_TO_BLACKLIST:
        print("\nBlacklisting " + str(len(WALLETS_TO_BLACKLIST)) + " wallets...")
        for address, category, notes in WALLETS_TO_BLACKLIST:
            try:
                await blacklist_wallet(address, category, notes)
                print("Blacklisted: " + address[:8] + "... | " + notes)
            except Exception as e:
                print("Error blacklisting " + address[:8] + ": " + str(e))

    print("\n========================================")
    print("Done! All wallets added successfully")
    print("========================================")


if __name__ == "__main__":
    asyncio.run(add_all_wallets())