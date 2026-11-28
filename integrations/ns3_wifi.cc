// Reference experiment for ns-3.43. All packets remain inside the simulator.
#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/wifi-module.h"

#include <iostream>

using namespace ns3;

int main(int argc, char** argv) {
    uint32_t clients = 4, seconds = 12, seed = 42;
    double distance = 10, rate = 12;
    CommandLine args;
    args.AddValue("clients", "Number of stations", clients);
    args.AddValue("seconds", "Traffic generation interval", seconds);
    args.AddValue("distance", "Station distance from the AP in meters", distance);
    args.AddValue("rate", "UDP packets per second per station", rate);
    args.AddValue("seed", "Random run number", seed);
    args.Parse(argc, argv);
    if (clients < 1 || clients > 24 || seconds < 3 || seconds > 30 ||
        !(distance >= 1 && distance <= 200 && rate >= 1 && rate <= 35)) return 2;
    RngSeedManager::SetSeed(1);
    RngSeedManager::SetRun(static_cast<uint64_t>(seed) + 1);

    NodeContainer ap, stations;
    ap.Create(1);
    stations.Create(clients);
    NodeContainer all(ap, stations);
    MobilityHelper mobility;
    mobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    mobility.Install(all);
    for (uint32_t i = 0; i < clients; ++i)
        stations.Get(i)->GetObject<MobilityModel>()->SetPosition(Vector(distance, 0, 0));

    YansWifiChannelHelper channel = YansWifiChannelHelper::Default();
    YansWifiPhyHelper phy;
    phy.SetChannel(channel.Create());
    WifiHelper wifi;
    wifi.SetStandard(WIFI_STANDARD_80211a);
    WifiMacHelper mac;
    SsidValue ssid(Ssid("netsense-simulated"));
    mac.SetType("ns3::ApWifiMac", "Ssid", ssid);
    auto apDevice = wifi.Install(phy, mac, ap);
    mac.SetType("ns3::StaWifiMac", "Ssid", ssid, "ActiveProbing", BooleanValue(false));
    auto stationDevices = wifi.Install(phy, mac, stations);

    InternetStackHelper internet;
    internet.Install(all);
    Ipv4AddressHelper addresses;
    addresses.SetBase("10.1.0.0", "255.255.255.0");
    auto destination = addresses.Assign(apDevice).GetAddress(0);
    addresses.Assign(stationDevices);
    PacketSinkHelper sink("ns3::UdpSocketFactory", InetSocketAddress(Ipv4Address::GetAny(), 9));
    auto receiver = sink.Install(ap.Get(0));
    receiver.Start(Seconds(0));
    UdpClientHelper client(destination, 9);
    uint32_t packets = static_cast<uint32_t>(seconds * rate);
    client.SetAttribute("MaxPackets", UintegerValue(packets));
    client.SetAttribute("Interval", TimeValue(Seconds(1.0 / rate)));
    client.SetAttribute("PacketSize", UintegerValue(512));
    auto senders = client.Install(stations);
    senders.Start(Seconds(1));
    Simulator::Stop(Seconds(seconds + 2));
    Simulator::Run();
    uint64_t transmitted = 0;
    for (uint32_t i = 0; i < senders.GetN(); ++i)
        transmitted += DynamicCast<UdpClient>(senders.Get(i))->GetTotalTx();
    uint64_t received = DynamicCast<PacketSink>(receiver.Get(0))->GetTotalRx();
    std::cout << "{\"tx_bytes\":" << transmitted << ",\"rx_bytes\":" << received
              << ",\"goodput_mbps\":" << (received * 8.0 / seconds / 1e6) << "}\n";
    Simulator::Destroy();
}
