import sys
import csv
import struct
from pathlib import Path

sys.setrecursionlimit(100000)

ENUM_SIZES = {
    'ActUrgency': 4, 'Category': 4, 'DifficultyTestType': 4,
    'EventCategory': 4, 'Frequency': 4, 'Genre': 4,
    'InteractionType': 4, 'InvitationDomain': 4,
    'InvitationRestriction': 4, 'LoggedInVia': 4,
    'Nature': 4, 'PrivilegeLevel': 4, 'PublishState': 4,
    'QualityAllowedOn': 4, 'RelationshipDirection': 4,
    'Urgency': 4, 'UserStatus': 4, 'ViaNetwork': 4
}

EMPTY_STRUCTS = {'DateTime', 'Int32', 'Int64'}

SCHEMAS = {
    'Domicile': [
        ('Name', 'str'), ('Description', 'str'), ('ImageName', 'str'),
        ('MaxHandSize', 'int32'), ('DefenceBonus', 'int32'),
        ('World', 'obj:World'), ('Id', 'int32')
    ],
    'Setting': [
        ('World', 'obj:World'), ('OwnerName', 'str'),
        ('Personae', 'list:Persona'), ('StartingArea', 'obj:Area'),
        ('StartingDomicile', 'obj:Domicile'), ('ItemsUsableHere', 'bool'),
        ('Exchange', 'obj:Exchange'), ('TurnLengthSeconds', 'int32'),
        ('MaxActionsAllowed', 'int32'), ('MaxCardsAllowed', 'int32'),
        ('ActionsInPeriodBeforeExhaustion', 'int32'),
        ('Description', 'str'), ('Name', 'str'), ('Id', 'int32')
    ],
    'Area': [
        ('Description', 'str'), ('ImageName', 'str'), ('World', 'obj:World'),
        ('MarketAccessPermitted', 'bool'), ('MoveMessage', 'str'),
        ('HideName', 'bool'), ('RandomPostcard', 'bool'),
        ('MapX', 'int32'), ('MapY', 'int32'),
        ('UnlocksWithQuality', 'obj:Quality'), ('ShowOps', 'bool'),
        ('PremiumSubRequired', 'bool'), ('Name', 'str'), ('Id', 'int32')
    ],
    'Event': [
        ('ChildBranches', 'list:Branch'), ('ParentBranch', 'obj:Branch'),
        ('QualitiesAffected', 'list:EventQEffect'),
        ('QualitiesRequired', 'list:EventQRequirement'),
        ('Image', 'str'), ('SecondImage', 'str'), ('Description', 'str'),
        ('Tag', 'str'), ('ExoticEffects', 'str'), ('Note', 'str'),
        ('ChallengeLevel', 'int32'), ('UnclearedEditAt', 'obj:DateTime'),
        ('LastEditedBy', 'obj:User'), ('Ordering', 'float'),
        ('ShowAsMessage', 'bool'), ('LivingStory', 'obj:LivingStory'),
        ('LinkToEvent', 'obj:Event'), ('Deck', 'obj:Deck'),
        ('Category', 'enum:EventCategory'), ('LimitedToArea', 'obj:Area'),
        ('World', 'obj:World'), ('Transient', 'bool'),
        ('Stickiness', 'int32'), ('MoveToAreaId', 'int32'),
        ('MoveToArea', 'obj:Area'), ('MoveToDomicile', 'obj:Domicile'),
        ('SwitchToSetting', 'obj:Setting'), ('FatePointsChange', 'int32'),
        ('BootyValue', 'int32'), ('LogInJournalAgainstQuality', 'obj:Quality'),
        ('Setting', 'obj:Setting'), ('Urgency', 'enum:Urgency'),
        ('Teaser', 'str'), ('OwnerName', 'str'),
        ('DateTimeCreated', 'struct:DateTime'), ('Distribution', 'int32'),
        ('Autofire', 'bool'), ('CanGoBack', 'bool'),
        ('Name', 'str'), ('Id', 'int32')
    ],
    'Branch': [
        ('SuccessEvent', 'obj:Event'), ('DefaultEvent', 'obj:Event'),
        ('RareDefaultEvent', 'obj:Event'), ('RareDefaultEventChance', 'int32'),
        ('RareSuccessEvent', 'obj:Event'), ('RareSuccessEventChance', 'int32'),
        ('ParentEvent', 'obj:Event'),
        ('QualitiesRequired', 'list:BranchQRequirement'),
        ('Image', 'str'), ('Description', 'str'), ('OwnerName', 'str'),
        ('DateTimeCreated', 'struct:DateTime'), ('CurrencyCost', 'int32'),
        ('Archived', 'bool'), ('RenameQualityCategory', 'opt:enum:Category'),
        ('ButtonText', 'str'), ('Ordering', 'int32'),
        ('Act', 'obj:Act'), ('ActionCost', 'int32'),
        ('Name', 'str'), ('Id', 'int32')
    ],
    'Quality': [
        ('QualitiesPossessedList', 'list:AspectQPossession'),
        ('RelationshipCapable', 'bool'), ('PluralName', 'str'),
        ('OwnerName', 'str'), ('Description', 'str'), ('Image', 'str'),
        ('Notes', 'str'), ('Tag', 'str'), ('Cap', 'opt:int32'),
        ('CapAdvanced', 'str'), ('HimbleLevel', 'int32'),
        ('UsePyramidNumbers', 'bool'), ('PyramidNumberIncreaseLimit', 'int32'),
        ('AvailableAt', 'str'), ('PreventNaming', 'bool'),
        ('CssClasses', 'str'), ('QEffectPriority', 'int32'),
        ('QEffectMinimalLimit', 'opt:int32'), ('World', 'obj:World'),
        ('Ordering', 'int32'), ('IsSlot', 'bool'),
        ('LimitedToArea', 'obj:Area'), ('AssignToSlot', 'obj:Quality'),
        ('ParentQuality', 'obj:Quality'), ('Persistent', 'bool'),
        ('Visible', 'bool'), ('Enhancements', 'list:QEnhancement'),
        ('EnhancementsDescription', 'str'),
        ('SecondChanceQuality', 'obj:Quality'), ('UseEvent', 'obj:Event'),
        ('DifficultyTestType', 'enum:DifficultyTestType'),
        ('DifficultyScaler', 'int32'), ('AllowedOn', 'enum:QualityAllowedOn'),
        ('Nature', 'enum:Nature'), ('Category', 'enum:Category'),
        ('LevelDescriptionText', 'str'), ('ChangeDescriptionText', 'str'),
        ('DescendingChangeDescriptionText', 'str'), ('LevelImageText', 'str'),
        ('VariableDescriptionText', 'str'), ('Name', 'str'), ('Id', 'int32')
    ],
    'Exchange': [
        ('Name', 'str'), ('Image', 'str'), ('Title', 'str'),
        ('Description', 'str'), ('Shops', 'list:Shop'),
        ('SettingIds', 'list:int32'), ('Id', 'int32')
    ],
    'Shop': [
        ('Name', 'str'), ('Image', 'str'), ('Description', 'str'),
        ('Ordering', 'int32'), ('Exchange', 'obj:Exchange'),
        ('Availabilities', 'list:Availability'),
        ('QualitiesRequired', 'list:ShopQRequirement'), ('Id', 'int32')
    ],
    'Availability': [
        ('Quality', 'obj:Quality'), ('Cost', 'int32'), ('SellPrice', 'int32'),
        ('InShop', 'obj:Shop'), ('PurchaseQuality', 'obj:Quality'),
        ('BuyMessage', 'str'), ('SellMessage', 'str'),
        ('SaleDescription', 'str'), ('Id', 'int32')
    ],
    'Persona': [
        ('QualitiesAffected', 'list:PersonaQEffect'),
        ('QualitiesRequired', 'list:PersonaQRequirement'),
        ('Description', 'str'), ('OwnerName', 'str'),
        ('Setting', 'obj:Setting'), ('DateTimeCreated', 'struct:DateTime'),
        ('Name', 'str'), ('Id', 'int32')
    ],
    'Bargain': [
        ('World', 'obj:World'), ('Tags', 'str'), ('Description', 'str'),
        ('Offer', 'obj:Quality'), ('Stock', 'int32'), ('Price', 'str'),
        ('QualitiesRequired', 'list:BargainQRequirement'),
        ('Teaser', 'str'), ('Name', 'str'), ('Id', 'int32')
    ],
    'Prospect': [
        ('World', 'obj:World'), ('Tags', 'str'), ('Description', 'str'),
        ('Setting', 'obj:Setting'), ('Request', 'obj:Quality'),
        ('Demand', 'int32'), ('Payment', 'str'),
        ('QualitiesAffected', 'list:ProspectQEffect'),
        ('QualitiesRequired', 'list:ProspectQRequirement'),
        ('Completions', 'list:Completion'), ('Name', 'str'), ('Id', 'int32')
    ],
    'Completion': [
        ('Prospect', 'obj:Prospect'), ('Description', 'str'),
        ('SatisfactionMessage', 'str'),
        ('QualitiesAffected', 'list:CompletionQEffect'),
        ('QualitiesRequired', 'list:CompletionQRequirement'), ('Id', 'int32')
    ],
    'Act': [
        ('Name', 'str'), ('ImageName', 'str'),
        ('InteractionType', 'enum:InteractionType'), ('Tag', 'str'),
        ('Urgency', 'enum:ActUrgency'),
        ('InvitationDomain', 'enum:InvitationDomain'),
        ('InvitationRestriction', 'enum:InvitationRestriction'),
        ('InviteMessage', 'str'), ('TwitterInviteMessage', 'str'),
        ('AcceptMessage', 'str'), ('CooperativeCompletionMessage', 'str'),
        ('WinMessage', 'str'), ('LoseMessage', 'str'),
        ('InviterModifier', 'str'), ('IsUnique', 'bool'),
        ('AssociatedQuality', 'obj:Quality'), ('Cooldown', 'opt:int32'),
        ('SocialEvent', 'obj:Event'), ('ChallengeOn', 'obj:Quality'),
        ('ParticipantsRequired', 'int32'),
        ('QualitiesAffectedOnTarget', 'list:ActQEffect'),
        ('QualitiesAffectedOnVictor', 'list:ActQEffectOnVictor'),
        ('QualitiesRequired', 'list:ActQRequirement'),
        ('QualitiesRequiredOnInviter', 'list:ActInviterQRequirement'),
        ('QualitiesAffectedOnInviterOnRejection', 'list:ActOnRejectQEffect'),
        ('SSAbilityType', 'str'), ('SSAbilityAnimation', 'str'),
        ('World', 'obj:World'), ('Id', 'int32')
    ],
    'Deck': [
        ('World', 'obj:World'), ('Name', 'str'), ('ImageName', 'str'),
        ('Ordering', 'int32'), ('Description', 'str'),
        ('Availability', 'enum:Frequency'), ('DrawSize', 'int32'),
        ('MaxCards', 'int32'), ('Id', 'int32')
    ],
    'LivingStory': [
        ('ImageName', 'str'), ('World', 'obj:World'), ('Name', 'str'),
        ('Message', 'str'), ('TwitterMessage', 'str'), ('Tag', 'str'),
        ('SubscriptionMessage', 'str'), ('AfterHours', 'int32'),
        ('Monetizable', 'bool'), ('NexCost', 'int32'),
        ('LinkedLivingStory', 'obj:LivingStory'),
        ('QualitiesAffected', 'list:LivingStoryQEffect'),
        ('QualitiesRequired', 'list:LivingStoryQRequirement'), ('Id', 'int32')
    ],
    'World': [
        ('GeneralQualityCatalogue', 'bool'), ('ShowCardTitles', 'bool'),
        ('CharacterCreationPageText', 'str'), ('EndPageText', 'str'),
        ('FrontPageText', 'str'), ('CustomCss', 'str'), ('Credits', 'str'),
        ('Description', 'str'), ('Name', 'str'), ('Domain', 'str'),
        ('Promoted', 'int32'), ('DefaultSetting', 'obj:Setting'),
        ('FacebookAuth', 'bool'), ('TwitterAuth', 'bool'), ('EmailAuth', 'bool'),
        ('FacebookAPIKey', 'str'), ('FacebookAppId', 'str'),
        ('FacebookAppSecret', 'str'), ('GameUserTwitterAuthToken', 'str'),
        ('GameUserTwitterAuthTokenSecret', 'str'), ('TwitterConsumerKey', 'str'),
        ('TwitterConsumerSecret', 'str'), ('TwitterCallbackUrl', 'str'),
        ('AmazonHostedImageUrl', 'str'), ('AmazonBucketName', 'str'),
        ('StyleSheet', 'str'), ('LogoImage', 'str'),
        ('DefaultStartingSetting', 'obj:Setting'), ('Owner', 'obj:User'),
        ('IsPortalWorld', 'bool'), ('Monetizes', 'bool'),
        ('PaymentEmailAddress', 'str'), ('SupportEmailAddress', 'str'),
        ('SystemFromEmailAddress', 'str'), ('LastUpdated', 'struct:DateTime'),
        ('UpdateNotes', 'str'), ('PublishState', 'enum:PublishState'),
        ('Genre', 'enum:Genre'), ('Id', 'int32')
    ],
    'User': [
        ('QualitiesPossessedList', 'list:UserQPossession'), ('Name', 'str'),
        ('StartedInWorld', 'obj:World'), ('EmailAddress', 'str'),
        ('FacebookEmail', 'str'), ('PasswordHash', 'str'),
        ('ConfirmationCode', 'str'), ('TwitterId', 'opt:int64'),
        ('FacebookId', 'opt:int64'), ('GoogleId', 'str'),
        ('GoogleAuthToken', 'str'), ('GoogleAuthTokenSecret', 'str'),
        ('GoogleEmail', 'str'), ('TwitterAuthToken', 'str'),
        ('TwitterAuthTokenSecret', 'str'), ('FacebookAuthToken', 'str'),
        ('FacebookAuthTokenSecret', 'str'), ('Source', 'str'),
        ('EnteredViaContentId', 'int32'), ('EnteredViaCharacterId', 'int32'),
        ('Status', 'enum:UserStatus'), ('EmailVerified', 'bool'),
        ('EchoViaNetwork', 'enum:ViaNetwork'),
        ('MessageViaNetwork', 'enum:ViaNetwork'),
        ('MessageAboutNastiness', 'bool'), ('MessageAboutNiceness', 'bool'),
        ('MessageAboutAnnouncements', 'bool'), ('StoryEventMessage', 'bool'),
        ('DefaultPrivilegeLevel', 'enum:PrivilegeLevel'),
        ('LoggedInVia', 'enum:LoggedInVia'), ('IsBroadcastTarget', 'bool'),
        ('MysteryPrizeTracking', 'int32'), ('Recruited', 'int32'),
        ('TempId', 'str'), ('CreatedAt', 'struct:DateTime'),
        ('LastLoggedInAt', 'obj:DateTime'), ('LastActiveAt', 'obj:DateTime'),
        ('IP', 'str'), ('LastAccessCode', 'str'),
        ('WorldPrivileges', 'list:UserWorldPrivilege'),
        ('SRPurchasedNexInLifetime', 'int32'),
        ('FatePointsGainedThroughGameInLifetime', 'int32'),
        ('Nex', 'int32'), ('Id', 'int32')
    ],
    'UserWorldPrivilege': [
        ('World', 'obj:World'), ('PrivilegeLevel', 'enum:PrivilegeLevel'),
        ('User', 'obj:User'), ('Id', 'int32')
    ],
}

BASE_QEFFECT = [
    ('ForceEquip', 'bool'), ('OnlyIfNoMoreThanAdvanced', 'str'),
    ('OnlyIfAtLeast', 'opt:int32'), ('OnlyIfNoMoreThan', 'opt:int32'),
    ('SetToExactlyAdvanced', 'str'), ('ChangeByAdvanced', 'str'),
    ('OnlyIfAtLeastAdvanced', 'str'), ('SetToExactly', 'opt:int32'),
    ('TargetQuality', 'obj:Quality'), ('TargetLevel', 'opt:int32'),
    ('CompletionMessage', 'str'), ('Level', 'int32'),
    ('AssociatedQuality', 'obj:Quality'), ('Id', 'int32')
]

BASE_QREQ = [
    ('MinLevel', 'opt:int32'), ('MaxLevel', 'opt:int32'),
    ('MinAdvanced', 'str'), ('MaxAdvanced', 'str'),
    ('AssociatedQuality', 'obj:Quality'), ('Id', 'int32')
]

SCHEMAS.update({
    'AspectQPossession': [
        ('Quality', 'obj:Quality'), ('XP', 'int32'),
        ('EffectiveLevelModifier', 'int32'), ('TargetQuality', 'obj:Quality'),
        ('TargetLevel', 'opt:int32'), ('CompletionMessage', 'str'),
        ('Level', 'int32'), ('AssociatedQuality', 'obj:Quality'), ('Id', 'int32')
    ],
    'UserQPossession': [
        ('XP', 'int32'), ('EffectiveLevelModifier', 'int32'),
        ('TargetQuality', 'obj:Quality'), ('TargetLevel', 'opt:int32'),
        ('CompletionMessage', 'str'), ('Level', 'int32'),
        ('AssociatedQuality', 'obj:Quality'), ('Id', 'int32')
    ],
    'QEnhancement': [('Level', 'int32'), ('AssociatedQuality', 'obj:Quality'), ('Id', 'int32')],
    'EventQEffect': [('Priority', 'opt:int32')] + BASE_QEFFECT,
    'PersonaQEffect': BASE_QEFFECT,
    'ProspectQEffect': BASE_QEFFECT,
    'CompletionQEffect': BASE_QEFFECT,
    'ActQEffect': BASE_QEFFECT,
    'ActQEffectOnVictor': [('Mirroring', 'bool')] + BASE_QEFFECT,
    'ActOnRejectQEffect': [('Mirroring', 'bool')] + BASE_QEFFECT,
    'LivingStoryQEffect': [('LivingStory', 'obj:LivingStory')] + BASE_QEFFECT,
    'EventQRequirement': BASE_QREQ,
    'PersonaQRequirement': BASE_QREQ,
    'ShopQRequirement': BASE_QREQ,
    'CompletionQRequirement': BASE_QREQ,
    'LivingStoryQRequirement': BASE_QREQ,
    'BargainQRequirement': [('CustomLockedMessage', 'str'), ('CustomUnlockedMessage', 'str')] + BASE_QREQ,
    'ProspectQRequirement': [('Prospect', 'obj:Prospect'), ('CustomLockedMessage', 'str'), ('CustomUnlockedMessage', 'str')] + BASE_QREQ,
    'BranchQRequirement': [
        ('DifficultyLevel', 'opt:int32'), ('DifficultyAdvanced', 'str'),
        ('VisibleWhenRequirementFailed', 'bool'),
        ('CustomLockedMessage', 'str'), ('CustomUnlockedMessage', 'str'),
        ('IsCostRequirement', 'bool')
    ] + BASE_QREQ,
    'ActQRequirement': [('DifficultyLevel', 'opt:int32'), ('Direction', 'enum:RelationshipDirection')] + BASE_QREQ,
    'ActInviterQRequirement': [('DifficultyLevel', 'opt:int32'), ('Direction', 'enum:RelationshipDirection'), ('VisibleWhenRequirementFailed', 'bool')] + BASE_QREQ,
})

FILE_TO_ROOT_TYPE = {
    'areas.bytes': 'Area', 'bargains.bytes': 'Bargain',
    'domiciles.bytes': 'Domicile', 'events.bytes': 'Event',
    'exchanges.bytes': 'Exchange', 'personas.bytes': 'Persona',
    'prospects.bytes': 'Prospect', 'qualities.bytes': 'Quality',
    'settings.bytes': 'Setting',
}

TRANSLATABLE_FIELDS = {
    'Name', 'Description', 'Teaser', 'ButtonText', 'Title', 'MoveMessage',
    'PluralName', 'LevelDescriptionText', 'ChangeDescriptionText',
    'DescendingChangeDescriptionText', 'LevelImageText',
    'VariableDescriptionText', 'EnhancementsDescription',
    'BuyMessage', 'SellMessage', 'SaleDescription', 'SatisfactionMessage',
    'CustomLockedMessage', 'CustomUnlockedMessage', 'CompletionMessage',
    'CharacterCreationPageText', 'EndPageText', 'FrontPageText', 'Message',
    'AvailableAt', 'Tag'
}

class CSharpBinaryReader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def read_bool(self) -> bool:
        val = self.data[self.pos] != 0
        self.pos += 1
        return val

    def read_int32(self) -> int:
        val = struct.unpack_from('<i', self.data, self.pos)[0]
        self.pos += 4
        return val

    def read_int64(self) -> int:
        val = struct.unpack_from('<q', self.data, self.pos)[0]
        self.pos += 8
        return val

    def read_float(self) -> float:
        val = struct.unpack_from('<f', self.data, self.pos)[0]
        self.pos += 4
        return val

    def read_7bit_int(self) -> int:
        count = 0
        shift = 0
        while True:
            b = self.data[self.pos]
            self.pos += 1
            count |= (b & 0x7F) << shift
            shift += 7
            if (b & 0x80) == 0:
                break
        return count

    def read_string(self) -> str:
        length = self.read_7bit_int()
        raw = self.data[self.pos : self.pos + length]
        self.pos += length
        try:
            return raw.decode('utf-8')
        except UnicodeDecodeError:
            return raw.decode('latin-1')

class CSharpBinaryWriter:
    def __init__(self):
        self.buf = bytearray()

    def write_bool(self, val: bool):
        self.buf.append(1 if val else 0)

    def write_int32(self, val: int):
        self.buf.extend(struct.pack('<i', val))

    def write_int64(self, val: int):
        self.buf.extend(struct.pack('<q', val))

    def write_float(self, val: float):
        self.buf.extend(struct.pack('<f', val))

    def write_7bit_int(self, val: int):
        v = val
        while v >= 0x80:
            self.buf.append((v | 0x80) & 0xFF)
            v >>= 7
        self.buf.append(v & 0xFF)

    def write_string(self, val: str):
        encoded = val.encode('utf-8')
        self.write_7bit_int(len(encoded))
        self.buf.extend(encoded)
        
    def get_bytes(self) -> bytes:
        return bytes(self.buf)


def deserialize_object(reader: CSharpBinaryReader, type_name: str):
    if type_name in ENUM_SIZES or type_name == 'int32':
        return reader.read_int32()
    if not reader.read_bool():
        return None
    if type_name in EMPTY_STRUCTS:
        return {}

    obj = {'__type__': type_name}
    for field_name, field_type in SCHEMAS[type_name]:
        if field_type == 'bool':
            obj[field_name] = reader.read_bool()
        elif field_type == 'int32':
            obj[field_name] = reader.read_int32()
        elif field_type == 'int64':
            obj[field_name] = reader.read_int64()
        elif field_type == 'float':
            obj[field_name] = reader.read_float()
        elif field_type == 'str':
            obj[field_name] = reader.read_string() if reader.read_bool() else None
        elif field_type == 'opt:int32':
            obj[field_name] = reader.read_int32() if reader.read_bool() else None
        elif field_type == 'opt:int64':
            obj[field_name] = reader.read_int64() if reader.read_bool() else None
        elif field_type.startswith('enum:'):
            obj[field_name] = reader.read_int32()
        elif field_type.startswith('opt:enum:'):
            obj[field_name] = reader.read_int32() if reader.read_bool() else None
        elif field_type.startswith('struct:'):
            obj[field_name] = {}
        elif field_type.startswith('obj:'):
            sub_type = field_type.split(':', 1)[1]
            obj[field_name] = deserialize_object(reader, sub_type) if reader.read_bool() else None
        elif field_type.startswith('list:'):
            sub_type = field_type.split(':', 1)[1]
            if reader.read_bool():
                count = reader.read_int32()
                obj[field_name] = [
                    reader.read_int32() if sub_type == 'int32' else deserialize_object(reader, sub_type)
                    for _ in range(count)
                ]
            else:
                obj[field_name] = None
    return obj


def serialize_object(writer: CSharpBinaryWriter, obj, type_name: str):
    if type_name in ENUM_SIZES or type_name == 'int32':
        writer.write_int32(obj)
        return
    if obj is None:
        writer.write_bool(False)
        return

    writer.write_bool(True)
    if type_name in EMPTY_STRUCTS:
        return

    for field_name, field_type in SCHEMAS[type_name]:
        val = obj[field_name]
        if field_type == 'bool':
            writer.write_bool(val)
        elif field_type == 'int32':
            writer.write_int32(val)
        elif field_type == 'int64':
            writer.write_int64(val)
        elif field_type == 'float':
            writer.write_float(val)
        elif field_type == 'str':
            writer.write_bool(val is not None)
            if val is not None:
                writer.write_string(val)
        elif field_type == 'opt:int32':
            writer.write_bool(val is not None)
            if val is not None:
                writer.write_int32(val)
        elif field_type == 'opt:int64':
            writer.write_bool(val is not None)
            if val is not None:
                writer.write_int64(val)
        elif field_type.startswith('enum:'):
            writer.write_int32(val)
        elif field_type.startswith('opt:enum:'):
            writer.write_bool(val is not None)
            if val is not None:
                writer.write_int32(val)
        elif field_type.startswith('struct:'):
            pass
        elif field_type.startswith('obj:'):
            writer.write_bool(val is not None)
            if val is not None:
             serialize_object(writer, val, field_type.split(':', 1)[1])
        elif field_type.startswith('list:'):
            sub_type = field_type.split(':', 1)[1]
            writer.write_bool(val is not None)
            if val is not None:
                writer.write_int32(len(val))
                for item in val:
                    if sub_type == 'int32':
                        writer.write_int32(item)
                    else:
                        serialize_object(writer, item, sub_type)


def process_strings(obj, mode: str, translations: dict, collected: dict, ctx: str = ""):
    if not isinstance(obj, dict) or '__type__' not in obj:
        return
    type_name = obj['__type__']
    curr_ctx = f"{type_name}#{obj['Id']}" if 'Id' in obj else ctx

    for field_name, field_type in SCHEMAS[type_name]:
        val = obj[field_name]
        if val is None:
            continue
        if field_type == 'str' and field_name in TRANSLATABLE_FIELDS and val.strip():
            if mode == 'extract':
                if val not in collected:
                    collected[val] = {'context': f"{curr_ctx}.{field_name}", 'count': 1}
                else:
                    collected[val]['count'] += 1
            elif mode == 'pack' and val in translations and translations[val].strip():
                obj[field_name] = translations[val]
        elif field_type.startswith('obj:'):
            process_strings(val, mode, translations, collected, curr_ctx)
        elif field_type.startswith('list:') and field_type != 'list:int32':
            for item in val:
                process_strings(item, mode, translations, collected, curr_ctx)


def extract_all(content_dir: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    total = 0
    for filename, root_type in FILE_TO_ROOT_TYPE.items():
        file_path = content_dir / filename
        if not file_path.exists():
            continue
        print(f"Читання {filename}...")
        raw = file_path.read_bytes()
        reader = CSharpBinaryReader(raw)
        try:
            items = [deserialize_object(reader, root_type) for _ in range(reader.read_int32())]
        except Exception as e:
            print(f"  [ПОМИЛКА] {e} на байті {reader.pos} / {len(raw)}")
            print("  Байти навколо:", raw[max(0, reader.pos-32):reader.pos+32].hex(' '))
            continue
        except Exception as e:
            print(f"  [ПОМИЛКА] {type(e).__name__}: {e} (позиція {reader.pos} з {len(raw)} байтів)")
            continue
        if reader.pos != len(raw):
            print(f"  [УВАГА] Прочитано {reader.pos} з {len(raw)} байтів!")
            print("  Наступні 32 байти:", raw[reader.pos:reader.pos+32].hex(' '))
        collected = {}
        for item in items:
            process_strings(item, 'extract', {}, collected)
        with open(out_dir / f"{file_path.stem}.csv", 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(['Context', 'Occurrences', 'Original', 'Translation'])
            for orig, meta in collected.items():
                w.writerow([meta['context'], meta['count'], orig, ''])
        total += len(collected)
        print(f"  -> Збережено {len(collected)} унікальних рядків")
    print(f"\nГотово! Усього: {total} унікальних рядків.")


def pack_all(content_dir: Path, csv_dir: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    for filename, root_type in FILE_TO_ROOT_TYPE.items():
        file_path = content_dir / filename
        if not file_path.exists():
            continue
        translations = {}
        csv_path = csv_dir / f"{file_path.stem}.csv"
        if csv_path.exists():
            with open(csv_path, 'r', encoding='utf-8-sig', newline='') as f:
                for row in csv.DictReader(f):
                    if row.get('Original') and row.get('Translation', '').strip():
                        translations[row['Original']] = row['Translation']
        print(f"Запакування {filename} (перекладено {len(translations)})...")
        raw = file_path.read_bytes()
        reader = CSharpBinaryReader(raw)
        items = [deserialize_object(reader, root_type) for _ in range(reader.read_int32())]
        if translations:
            for item in items:
                process_strings(item, 'pack', translations, {})
        writer = CSharpBinaryWriter()
        writer.write_int32(len(items))
        for item in items:
            serialize_object(writer, item, root_type)
        out_bytes = writer.get_bytes()
        if not translations and out_bytes != raw:
            print(f"  [ПОМИЛКА] Контрольна сума не збіглася для {filename}!")
        (out_dir / filename).write_bytes(out_bytes)
        print(f"  -> Збережено ({len(out_bytes)} байтів)")


if __name__ == '__main__':
    cmd = sys.argv[1].lower() if len(sys.argv) > 1 else ''
    if cmd == 'extract' and len(sys.argv) == 4:
        extract_all(Path(sys.argv[2]), Path(sys.argv[3]))
    elif cmd == 'pack' and len(sys.argv) == 5:
        pack_all(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        print("Використання:\n  python skies_tool.py extract <content_dir> <csv_dir>\n  python skies_tool.py pack <content_dir> <csv_dir> <out_dir>")
