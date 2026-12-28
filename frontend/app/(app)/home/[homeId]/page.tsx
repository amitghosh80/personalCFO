import HomeDashboard from "@/components/HomeDashboard";

export default function HomeDetailPage({ params }: { params: { homeId: string } }) {
  return <HomeDashboard homeId={Number(params.homeId)} />;
}
