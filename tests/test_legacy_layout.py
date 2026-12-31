"""Full 1.20 settings images survive the first boot, whichever password width wrote them.

fashberg firmware and the 1.20-jrs/1.20.titiviking builds share network flag
0x64. The latter store a 64-byte Wi-Fi password, so every later field sits 32
bytes further. The image builder below is independent of the firmware's reader.
"""
import re
import unittest

import native_support as native
from native_support import NETWORK, ROOT, method
import test_network_strings as network_strings


def application_fields():
    """Registration calls of the clock, thermostat and logging devices, in boot order."""
    fields = []
    for name, end in (("WClock.h", "parseTimeZone(this->timeZoneConfig"),
                      ("WBecaDevice.h", "this->mcuId ="), ("WLogDevice.h", None)):
        text = (ROOT / "WThermostat" / name).read_text()
        for kind, key, length in re.findall(
                r"network->getSettings\(\)->set(String|Byte|UnsignedLong)\((PROP_\w+)(?:,\s*(\d+),)?",
                text.split(end)[0] if end else text):
            fields.append((kind, key, int(length or 0)))
    return fields


BUILDER = r'''
struct Image {
    std::string idx="Living-Room-0123", ssid=std::string(28,'s')+"wifi", password="wifi-password";
    byte flags=11;
    std::string server="192.168.1.10", port="8883", user="mqtt-user-012345", mqttPassword=std::string(28,'m')+"pass",
        topic="home/"+std::string(27,'t'), stateTopic="stat", setTopic="cmnd",
        ntp="ntp.example.org", zone="99", dst="0,3,0,2,120", standard="0,10,0,3,60";
    byte app[19]={BITS,2,3, 0xff,0xff,0xff,0xff, 0xff,0xff,0xff,0xff, MODEL,4, 5,2, 0xff,0xff,0xff,0xff};
    static constexpr byte BITS=1|16|32, MODEL=1;
    // `stale` fills everything the firmware never wrote, such as the bytes
    // that an older, longer value left behind a string's terminator.
    unsigned write(byte* bytes,unsigned passwordWidth,byte stale) const {
        memset(bytes,stale,512);memset(bytes+504,0xff,1024-504);
        bytes[0]=0x64;bytes[1]=0xf1;unsigned at=2;
        auto text=[&](const std::string& value,unsigned width){
            const size_t length=std::min<size_t>(value.size(),width);
            memcpy(bytes+at,value.data(),length);if(length<width)bytes[at+length]=0;at+=width;};
        text(idx,16);text(ssid,32);text(password,passwordWidth);bytes[at++]=flags;
        text(server,32);assert(at==(passwordWidth==64?147U:115U));
        text(port,4);text(user,16);text(mqttPassword,32);text(topic,32);text(stateTopic,16);text(setTopic,16);
        text(ntp,32);text(zone,6);text(dst,14);text(standard,14);
        memcpy(bytes+at,app,sizeof(app));at+=sizeof(app);
        assert(at==(passwordWidth==64?348U:316U));
        return at;
    }
};
'''


def fixture():
    fields = application_fields()
    expected = [("String", "PROP_NTPSERVER", 32), ("String", "PROP_TIMEZONE", 6), ("String", "PROP_TIMEDST", 14),
                ("String", "PROP_TIMESTD", 14), ("Byte", "PROP_BECABITS1", 0), ("Byte", "PROP_BECABITS2", 0),
                ("Byte", "PROP_DEADZONETEMP", 0), ("UnsignedLong", "PROP_BECARES1", 0),
                ("UnsignedLong", "PROP_BECARES5", 0), ("Byte", "PROP_THERMOSTATMODEL", 0),
                ("Byte", "PROP_SCHEDULESDAYOFFSET", 0), ("Byte", "PROP_LOGLEVELBYTE", 0),
                ("Byte", "PROP_LOGLEVELWEBBYTE", 0), ("UnsignedLong", "PROP_LOGRES1", 0)]
    if fields != expected:
        raise AssertionError(f"Stored application fields changed: {fields}")
    register = "".join(
        f's.setString("{key}",{length},"default");' if kind == "String" else
        f's.setUnsignedLong("{key}",7);' if kind == "UnsignedLong" else f's.setByte("{key}",99);'
        for kind, key, length in fields)
    loader = network_strings.NetworkStringTests.loader()
    # The production boot sequence also marks the migrated recovery flags.
    marker = "};\nstruct Beca{"
    assert loader.count(marker) == 1
    loader = loader.replace(marker, method(NETWORK, "migrateRecoverySettings") + marker)
    return loader + BUILDER + "void application(WSettings& s){" + register + r'''}
void verify(Probe& p,const Image& w,unsigned width){
    WSettings& s=*p.settings;
    assert(p.getIdx()==w.idx && p.getSsid()==w.ssid && p.getMqttServer()==w.server);
    assert(p.getMqttPort()==w.port && p.getMqttUser()==w.user && p.getMqttPassword()==w.mqttPassword);
    assert(p.getMqttTopic()==w.topic);
    assert(p.wifiPasswordReady && p.getPassword()==w.password.substr(0,width));
    assert((s.getByte(PROP_NETBITS1)&~(NETBITS1_RECOVERY_MIGRATED|NETBITS1_APFALLBACK|NETBITS1_AUTH_DISABLED))==(w.flags&~NETBITS1_APFALLBACK));
    assert(p.isSupportingMqtt()==bool(w.flags&1) && p.isSupportingMqttHASS()==bool(w.flags&2));
    assert(p.isSupportingMqttSingleValues()==bool(w.flags&8) && !p.isStaticIpEnabled() && !p.bssidLocked);
    assert(s.getString("PROP_NTPSERVER")==w.ntp && s.getString("PROP_TIMEZONE")==w.zone);
    assert(s.getString("PROP_TIMEDST")==w.dst && s.getString("PROP_TIMESTD")==w.standard);
    assert(s.getByte("PROP_BECABITS1")==w.app[0] && s.getByte("PROP_BECABITS2")==w.app[1]);
    assert(s.getByte("PROP_DEADZONETEMP")==w.app[2]);
    assert(s.getUnsignedLong("PROP_BECARES1")==UINT32_MAX && s.getUnsignedLong("PROP_BECARES5")==UINT32_MAX);
    assert(s.getByte("PROP_THERMOSTATMODEL")==w.app[11] && s.getByte("PROP_SCHEDULESDAYOFFSET")==w.app[12]);
    assert(s.getByte("PROP_LOGLEVELBYTE")==w.app[13] && s.getByte("PROP_LOGLEVELWEBBYTE")==w.app[14]);
    assert(s.getUnsignedLong("PROP_LOGRES1")==UINT32_MAX);
}
// Follows setup(): load, register, mark, save.
bool boot(const Image& w,unsigned width){
    Probe p;
    application(*p.settings);
    if(p.settings->writesEnabled)verify(p,w,width);
    p.migrateRecoverySettings();
    if(!p.settings->settingsNeedsUpdate())return true;
    p.deleteSettingsOld();
    return p.settings->save();
}
const std::string hex64="0123456789abcdefABCDEF0123456789abcdefABCDEF0123456789abcdef0123";
std::string secret(unsigned length){
    if(length==64)return hex64;
    std::string text;for(unsigned i=0;i<length;++i)text+=char('!'+i);return text;  // Every byte differs.
}
'''


class LegacyLayoutTests(unittest.TestCase):
    compile_run = native.NativeTests.compile_run

    def test_every_field_survives_from_both_password_widths(self):
        self.compile_run(fixture() + r'''
int main(){
    unsigned images=0;
    // A digit as stale byte imitates port digits in the wrong place.
    for(unsigned width:{32U,64U})for(byte stale:{byte(0),byte(0xff),byte('7'),byte(0xa5)})
    for(unsigned length:{0U,8U,31U,32U,33U,48U,63U,64U})
    for(const char* server:{"192.168.1.10","10.0.0.5","broker.local","mqtt-server-with-a-32-byte-name.x",""})
    for(const char* port:{"1883","8883","883"}){
        if(length>width || (length && length<8))continue;
        Image w;w.password=secret(length);w.server=std::string(server).substr(0,32);w.port=port;
        w.write(EEPROM.bytes.data(),width,stale);
        assert(WLegacyLayout::hasWidePassword([](int at){return EEPROM.bytes[at];})==(width==64));
        assert(boot(w,width));
        assert(EEPROM.bytes[0]==FLAG_OPTIONS_NETWORK_CURRENT && EEPROM.bytes[1]==0xf1);
        const auto migrated=EEPROM.bytes;const unsigned commits=EEPROM.commits;
        assert(boot(w,width));  // The next boot reads the new layout and writes nothing.
        assert(EEPROM.bytes==migrated && EEPROM.commits==commits);
        ++images;
    }
    assert(images==4*3*5*(4+8));
}
''', 'legacy_layout_fields')

    def test_flags_and_ambiguous_images(self):
        self.compile_run(fixture() + r'''
int main(){
    for(unsigned width:{32U,64U})for(unsigned flags=0;flags<16;++flags){
        Image w;w.flags=flags;w.write(EEPROM.bytes.data(),width,0xff);
        assert(boot(w,width) && boot(w,width));
    }
    // Digits at both positions: an MQTT password with digits in that place is
    // more likely than a broker name starting with four digits.
    Image w;w.mqttPassword="abcdefghijkl1883mnop";w.write(EEPROM.bytes.data(),32,0);
    assert(EEPROM.bytes[147]=='1' && EEPROM.bytes[150]=='3' && boot(w,32) && boot(w,32));
    // Erased flash is not a settings image.
    EEPROM.bytes.fill(0xff);
    assert(!WLegacyLayout::hasWidePassword([](int at){return EEPROM.bytes[at];}));
}
''', 'legacy_layout_flags')

    def test_failed_write_keeps_the_old_image(self):
        self.compile_run(fixture() + r'''
int main(){
    for(unsigned width:{32U,64U})for(unsigned length:{12U,32U,63U}){
        if(length>width)continue;
        Image w;w.password=secret(length);w.write(EEPROM.bytes.data(),width,0);
        const auto original=EEPROM.bytes;
        EEPROM.commitOk=false;assert(!boot(w,width));
        assert(EEPROM.bytes==original);
        EEPROM.commitOk=true;assert(boot(w,width)&&boot(w,width));
    }
    // 64 characters that are not a hexadecimal key cannot be a valid password.
    // Keep the old image rather than store a shortened copy.
    Image w;w.password=std::string(64,'x');w.write(EEPROM.bytes.data(),64,0);
    const auto original=EEPROM.bytes;
    assert(!boot(w,64) && EEPROM.bytes==original);
}
''', 'legacy_layout_failed_write')

    def test_power_loss_during_migration(self):
        self.compile_run("#define TEST_FLASH_SECTORS\n" + fixture() + r'''
bool powered(const Image& w,unsigned width,int cut){
    EEPROM.end();EEPROM.~WSettingsFlash();new (&EEPROM) WSettingsFlash(0);
    ESP.remaining=cut;return boot(w,width);
}
int main(){
    for(unsigned width:{32U,64U})for(unsigned length:{12U,63U}){
        if(length>width)continue;
        Image w;w.password=secret(length);
        ESP.bytes.fill(0xff);
        w.write(ESP.bytes.data()+4096,width,0xa5);  // 1.20 uses the second sector.
        const auto original=ESP.bytes;
        // The password record and the new layout are two commits of about 5.1 KB.
        for(int cut=0;cut<11000;cut+=(cut%5132>5100||cut%5132<4)?1:197){
            ESP.bytes=original;
            powered(w,width,cut);
            assert(powered(w,width,-1) && powered(w,width,-1));
        }
    }
}
''', 'legacy_layout_power_loss')


if __name__ == "__main__":
    unittest.main()
