import Image from "next/image";
import { ArticleList } from "@/components/home/ArticleList";

export default function HomePage() {
  return (
    <div className="flex flex-col gap-6">
      <Image
        src="/home-title-image.jpg"
        alt=""
        width={1100}
        height={160}
        priority
        className="h-40 w-full rounded-xl object-cover"
      />
      <ArticleList />
    </div>
  );
}
